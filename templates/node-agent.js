'use strict'
// Example of a complete non-Python agent using only the JSONL protocol.
const readline = require('node:readline')
const send = msg => process.stdout.write(JSON.stringify(msg) + '\n')
const input = readline.createInterface({ input: process.stdin, crlfDelay: Infinity })
function decide ({ view, allowed }) {
  const team = view['coop.squad@1']
  if (team?.contact === 'visible' && team.leader_ref && allowed.includes('coop.follow@1')) {
    return { action: 'coop.follow@1', args: { target: team.leader_ref } }
  }
  return { abstain: true }
}
input.on('line', line => {
  const msg = JSON.parse(line)
  if (msg.type === 'init' && msg.protocol === '1.0') send({ type: 'ready', protocol: '1.0' })
  if (msg.type === 'close') input.close()
  if (msg.type !== 'decision_request') return
  const { session_id, epoch, window_id, control_rev, obs_seq } = msg
  send({ ...decide(msg), type: 'proposal', session_id, epoch, window_id, control_rev, based_on_seq: obs_seq })
})
