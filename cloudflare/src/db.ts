/** Thrown when a guard or unique key shows that the data changed since it was read. */
export class WriteConflict extends Error {}
export class StorageUnavailable extends Error {}

/**
 * Self-imposed ceiling for one Worker invocation. Every statement is counted,
 * also those inside `batch()`, which is stricter than the documented D1 rule.
 */
export const MAX_STATEMENTS = 48

/** D1 accepts 2,000,000 bytes per string or row; leave room for the other columns. */
export const MAX_JSON_BYTES = 1_800_000

export class Db {
  private readonly d1: D1Database
  private used = 0

  constructor(d1: D1Database) {
    this.d1 = d1
  }

  get remaining(): number {
    return MAX_STATEMENTS - this.used
  }

  statement(sql: string, ...values: (string | number | null)[]): D1PreparedStatement {
    return this.d1.prepare(sql).bind(...values)
  }

  async all<Row>(sql: string, ...values: (string | number | null)[]): Promise<Row[]> {
    this.spend(1)
    try {
      return (await this.statement(sql, ...values).all<Row>()).results
    } catch (error) {
      throw translate(error)
    }
  }

  /** One transaction: either every statement takes effect or none does. */
  async batch(statements: D1PreparedStatement[]): Promise<void> {
    this.spend(statements.length)
    try {
      await this.d1.batch(statements)
    } catch (error) {
      throw translate(error)
    }
  }

  private spend(count: number): void {
    if (count > this.remaining) throw new StorageUnavailable('statement budget exceeded')
    this.used += count
  }

  /**
   * Aborts the surrounding batch unless `condition` holds. An UPDATE that
   * matches no row is not an error in D1, so later statements would still
   * commit; a violated NOT NULL constraint rolls the whole batch back. When the
   * condition holds, the SELECT is empty and nothing is inserted.
   */
  guard(condition: string, ...values: (string | number | null)[]): D1PreparedStatement {
    return this.statement(
      `INSERT INTO idempotency_records (owner_id) SELECT NULL WHERE NOT (${condition})`, ...values,
    )
  }
}

function translate(error: unknown): Error {
  const message = error instanceof Error ? error.message : ''
  // Only these two are concurrency signals. Any other constraint is a defect.
  if (/UNIQUE constraint failed|NOT NULL constraint failed: idempotency_records\.owner_id/.test(message)) {
    return new WriteConflict()
  }
  return new StorageUnavailable()
}
