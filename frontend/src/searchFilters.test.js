import test from 'node:test';
import assert from 'node:assert/strict';
import { activeFilterLabels, DEFAULT_SEARCH_PARAMS, normalizeSearchParams, resetAdvancedFilters, validateSearchFilters } from './searchFilters.js';

test('reset keeps the location and clears advanced filters', () => {
  const applied = { ...DEFAULT_SEARCH_PARAMS, category: 'Restaurants', location: 'Dubai', country: 'UAE', website_availability: 'no_website', min_reviews: '50', min_rating: '4.0', business_status: 'all' };
  const reset = resetAdvancedFilters(applied);
  assert.equal(reset.category, 'Restaurants');
  assert.equal(reset.location, 'Dubai');
  assert.equal(reset.country, 'UAE');
  assert.equal(reset.website_availability, 'all');
  assert.equal(reset.min_reviews, '');
  assert.equal(reset.min_rating, '');
  assert.equal(reset.business_status, 'operational_only');
});

test('old saved searches receive safe defaults', () => {
  const params = normalizeSearchParams({ category: 'Gyms', location: 'Bengaluru' });
  assert.equal(params.business_status, 'operational_only');
  assert.equal(params.website_availability, 'all');
  assert.equal(params.country, '');
});

test('range validation and active labels', () => {
  assert.match(validateSearchFilters({ ...DEFAULT_SEARCH_PARAMS, min_reviews: '51', max_reviews: '50' }), /Minimum reviews/);
  assert.match(validateSearchFilters({ ...DEFAULT_SEARCH_PARAMS, min_rating: '4.6', max_rating: '4.5' }), /Minimum rating/);
  assert.equal(validateSearchFilters({ ...DEFAULT_SEARCH_PARAMS, min_reviews: '0', max_reviews: '10', min_rating: '4.0' }), '');
  assert.deepEqual(activeFilterLabels({ ...DEFAULT_SEARCH_PARAMS, website_availability: 'no_website', min_reviews: '50' }), ['No website reported', 'Reviews: 50–∞', 'Operational only']);
});
