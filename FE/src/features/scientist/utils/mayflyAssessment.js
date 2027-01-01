export function isMayflyAssessmentGroup(group) {
  return group?.source?.trim().toLowerCase() === 'mndot mayfly'
    && group.group_name?.trim().toLowerCase() === 'mndot mayfly - i-94 westbound'
}
