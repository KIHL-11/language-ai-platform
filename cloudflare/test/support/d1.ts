import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { DatabaseSync, type SQLInputValue } from 'node:sqlite'

const MIGRATIONS = join(import.meta.dirname, '../../migrations')
/** Every migration in the order Wrangler applies them. */
export const migrations = readdirSync(MIGRATIONS).sort().map((name) => readFileSync(join(MIGRATIONS, name), 'utf8'))

// developers.cloudflare.com/d1/platform/limits, and the stricter 50 queries the task sets.
const MAX_QUERIES = 50
const MAX_PARAMETERS = 100
const MAX_SQL_BYTES = 100_000
const MAX_VALUE_BYTES = 2_000_000
const MAX_COMPOUND_TERMS = 5

const bytes = (value: string) => Buffer.byteLength(value, 'utf8')

class Statement {
  readonly owner: FakeD1
  readonly sql: string
  readonly values: unknown[]

  constructor(owner: FakeD1, sql: string, values: unknown[] = []) {
    this.owner = owner
    this.sql = sql
    this.values = values
  }

  bind(...values: unknown[]): Statement {
    return new Statement(this.owner, this.sql, values)
  }

  async all(): Promise<{ results: unknown[]; success: true }> {
    await this.owner.turn()
    return this.owner.execute(this)
  }
}

/**
 * D1 test double: the real migrations and the real SQL run on real SQLite. It
 * adds D1's limits, error wrapping and batch transactions. Every statement is
 * counted, including those inside a batch (D1 itself counts a batch as one).
 */
export class FakeD1 {
  readonly sqlite = new DatabaseSync(':memory:')
  /** Statements since the last `beginInvocation()`. */
  queries = 0
  batches = 0
  maxParameters = 0
  private interleave: { skip: number; action: () => unknown } | null = null

  constructor() {
    for (const migration of migrations) this.sqlite.exec(migration)
  }

  beginInvocation(): void {
    this.queries = 0
    this.batches = 0
    this.maxParameters = 0
  }

  /** Runs `action` once, as a concurrent writer, right before the (skip+1)-th next D1 call. */
  before(skip: number, action: () => unknown): void {
    this.interleave = { skip, action }
  }

  async turn(): Promise<void> {
    await Promise.resolve()
    const pending = this.interleave
    if (pending === null) return
    if (pending.skip > 0) {
      pending.skip -= 1
      return
    }
    this.interleave = null
    const { queries, batches, maxParameters } = this
    await pending.action()
    Object.assign(this, { queries, batches, maxParameters })
  }

  prepare(sql: string): Statement {
    return new Statement(this, sql)
  }

  async batch(statements: Statement[]): Promise<unknown[]> {
    await this.turn()
    this.batches += 1
    // Synchronous from BEGIN to COMMIT: D1 also runs a batch without interleaving.
    this.sqlite.exec('BEGIN IMMEDIATE')
    try {
      const results = statements.map((statement) => this.execute(statement))
      this.sqlite.exec('COMMIT')
      return results
    } catch (error) {
      this.sqlite.exec('ROLLBACK')
      throw error
    }
  }

  execute({ sql, values }: Statement): { results: unknown[]; success: true } {
    this.queries += 1
    this.maxParameters = Math.max(this.maxParameters, values.length)
    if (this.queries > MAX_QUERIES) throw new Error('Too many API requests by single Worker invocation')
    if (values.length > MAX_PARAMETERS) throw new Error('D1_ERROR: too many SQL variables: SQLITE_ERROR')
    if (bytes(sql) > MAX_SQL_BYTES) throw new Error('D1_ERROR: statement too long: SQLITE_TOOBIG')
    if ((sql.match(/\b(UNION|INTERSECT|EXCEPT)\b/gi)?.length ?? 0) >= MAX_COMPOUND_TERMS) {
      throw new Error('D1_ERROR: too many terms in compound SELECT: SQLITE_ERROR')
    }
    for (const value of values) {
      if (value !== null && typeof value !== 'string' && typeof value !== 'number') {
        throw new Error(`D1_TYPE_ERROR: Type '${typeof value}' not supported`)
      }
      if (typeof value === 'string' && bytes(value) > MAX_VALUE_BYTES) {
        throw new Error('D1_ERROR: string or blob too big: SQLITE_TOOBIG')
      }
    }
    try {
      return { results: this.sqlite.prepare(sql).all(...values as SQLInputValue[]), success: true }
    } catch (error) {
      const message = (error as Error).message
      throw new Error(`D1_ERROR: ${message}: ${/constraint/.test(message) ? 'SQLITE_CONSTRAINT' : 'SQLITE_ERROR'}`)
    }
  }

  rows<Row = Record<string, unknown>>(sql: string): Row[] {
    return this.sqlite.prepare(sql).all() as Row[]
  }
}
