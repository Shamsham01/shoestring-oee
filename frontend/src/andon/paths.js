// "manning" is now a static board route. Saved Andon views are still reachable
// through the explicit views route if an older installation used that slug.
export function andonViewPath(slug) {
  return slug === 'manning' ? '/tv/views/manning' : `/tv/${slug}`
}
