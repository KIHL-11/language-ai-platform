import net from 'node:net'

// Tests are offline by contract. Anything that is not explicitly mocked fails loudly.
function refuse(): never {
  throw new Error('Unmocked network access in an offline test')
}
globalThis.fetch = async () => refuse()
net.Socket.prototype.connect = refuse
