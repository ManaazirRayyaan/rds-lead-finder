export const DEFAULT_ADVANCED_FILTERS = Object.freeze({
  website_availability: 'all', min_reviews: '', max_reviews: '',
  min_rating: '', max_rating: '', business_status: 'operational_only',
});

export const DEFAULT_SEARCH_PARAMS = Object.freeze({
  category: '', location: '', locality: '', state: '', country: '', keyword: '', radius_m: '',
  ...DEFAULT_ADVANCED_FILTERS,
});

export const normalizeSearchParams = (params = {}) => ({ ...DEFAULT_SEARCH_PARAMS, ...params });
export const resetAdvancedFilters = (params) => ({ ...normalizeSearchParams(params), ...DEFAULT_ADVANCED_FILTERS });

export function validateSearchFilters(params) {
  for (const field of ['min_reviews', 'max_reviews']) {
    const value = params[field];
    if (value !== '' && value != null && (!/^\d+$/.test(String(value)) || !Number.isSafeInteger(Number(value)))) {
      return 'Review counts must be whole numbers of zero or more.';
    }
  }
  for (const field of ['min_rating', 'max_rating']) {
    const value = params[field];
    if (value !== '' && value != null && (!Number.isFinite(Number(value)) || Number(value) < 0 || Number(value) > 5)) {
      return 'Ratings must be between 0.0 and 5.0.';
    }
  }
  if (params.min_reviews !== '' && params.max_reviews !== '' && Number(params.min_reviews) > Number(params.max_reviews)) {
    return 'Minimum reviews cannot exceed maximum reviews.';
  }
  if (params.min_rating !== '' && params.max_rating !== '' && Number(params.min_rating) > Number(params.max_rating)) {
    return 'Minimum rating cannot exceed maximum rating.';
  }
  return '';
}

export function activeFilterLabels(params) {
  const p = normalizeSearchParams(params);
  const labels = [];
  if (p.website_availability === 'has_website') labels.push('Has website');
  if (p.website_availability === 'no_website') labels.push('No website reported');
  if (p.min_reviews !== '' || p.max_reviews !== '') labels.push(`Reviews: ${p.min_reviews || '0'}–${p.max_reviews || '∞'}`);
  if (p.min_rating !== '' || p.max_rating !== '') labels.push(`Rating: ${p.min_rating || '0'}–${p.max_rating || '5'}`);
  if (p.business_status === 'include_temporary') labels.push('Operational + temporarily closed');
  else if (p.business_status === 'all') labels.push('All except permanently closed');
  else labels.push('Operational only');
  return labels;
}
