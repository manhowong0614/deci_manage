
const checkInReward = 3
const dayLength = 86400000
const beijingOffset = 8 * 3600000

function learningDay(time) {
  return new Date(time + beijingOffset).toISOString().slice(0, 10)
}
function untilTomorrow(time) {
  return dayLength - ((time + beijingOffset) % dayLength)
}
function dailyCheckIn(d, now = Date.now()) {
  const day = learningDay(now)
  const key = 'checkin/' + day
  const w = d.wallet
  const claimed = Boolean((d.checkInXp || {})[day]) || w.entries.some(entry => entry.id === key)
  const today = time => Number.isFinite(time) && learningDay(time) === day
  const finishedRound = d.rounds.some(round => round.total > 0 && today(round.at))
  const finishedClinic = Object.values(w.plans || {}).some(plan => plan.latest && today(plan.latest.at))
  return {key, day, reward:checkInReward, state:claimed ? 'claimed' : finishedRound || finishedClinic ? 'ready' : 'pending'}
}
function claimCheckIn(d, now = Date.now()) {
  const status = dailyCheckIn(d, now)
  if (status.state !== 'ready') return 0
  if (!d.checkInXp) d.checkInXp = {}
  d.checkInXp[status.day] = status.reward
  return status.reward
}
export default {learningDay,dailyCheckIn,claimCheckIn,untilTomorrow}
