const MAYFLY_GROUP_NAMES = new Set([
  'mndot mayfly - i-94 westbound',
  'mndot mayfly - i-94 wb - april 2016',
])

export function isMayflyAssessmentGroup(group) {
  return group?.source?.trim().toLowerCase() === 'mndot mayfly'
    && MAYFLY_GROUP_NAMES.has(group.group_name?.trim().toLowerCase())
}
