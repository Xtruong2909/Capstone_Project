export function crossingSpeed(row, direction) {
  const prefix = direction === 'forward' ? 'a_to_b_' : direction === 'reverse' ? 'b_to_a_' : ''
  const mean = row[`${prefix}mean_speed_kmh`]
  const samples = row[`${prefix}speed_sample_count`]
  return Number.isFinite(mean) && mean >= 0 && Number.isInteger(samples) && samples > 0
    ? { meanSpeed: mean, speedSamples: samples } : { meanSpeed: null, speedSamples: 0 }
}

export function summarizeCrossingSpeed(minutes, direction) {
  let speedSum = 0
  let speedSamples = 0
  for (const row of minutes) {
    const sample = crossingSpeed(row, direction)
    if (sample.speedSamples) { speedSum += sample.meanSpeed * sample.speedSamples; speedSamples += sample.speedSamples }
  }
  return { meanSpeed: speedSamples ? speedSum / speedSamples : null, speedSamples }
}
