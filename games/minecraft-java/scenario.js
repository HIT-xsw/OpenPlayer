'use strict'

// One deliberately narrow local protocol/version and one small collection area.
const HOST = '127.0.0.1'
const VERSION = '1.16.5'
const SPAWN = [4.5, 5, 6.5]
const LOGS = [[4, 5, 9], [4, 5, 11], [4, 5, 13]]
const portOf = (value = 25565) => {
  const port = Number(value)
  if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error('BAD_PORT')
  return port
}
module.exports = { HOST, VERSION, SPAWN, LOGS, portOf }
