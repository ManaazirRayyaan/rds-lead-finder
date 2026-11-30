import assert from 'node:assert/strict';
import test from 'node:test';
import { hasUnresolved, preferredTemplate, whatsappUrl } from './outreach.js';

const templates = [
  { id: 1, name: 'General Business Introduction', channel: 'email' },
  { id: 2, name: 'Website Development Introduction', channel: 'email' },
  { id: 3, name: 'Website Redesign Offer', channel: 'email' },
  { id: 4, name: 'Restaurant Website Offer', channel: 'email' },
  { id: 5, name: 'WhatsApp Business Introduction', channel: 'whatsapp' },
  { id: 6, name: 'Salon Website Development', channel: 'email' },
  { id: 7, name: 'Salon WhatsApp Introduction', channel: 'whatsapp' },
];

test('suggestions reflect live business details without claiming a need', () => {
  assert.equal(preferredTemplate(templates, 'email', {}, { name: 'Royal Cafe' }).id, 4);
  assert.equal(preferredTemplate(templates, 'email', {}, { website_availability: 'no_website_reported' }).id, 2);
  assert.equal(preferredTemplate(templates, 'email', {}, { website: 'https://example.com' }).id, 3);
  assert.equal(preferredTemplate(templates, 'email', {}, {}).id, 1);
  assert.equal(preferredTemplate(templates, 'whatsapp', {}, {}).id, 5);
  assert.equal(preferredTemplate(templates, 'email', { name: 'KK Salons' }, {}).id, 6);
  assert.equal(preferredTemplate(templates, 'whatsapp', { name: 'KK Salons' }, {}).id, 7);
});

test('WhatsApp click-to-chat contains edited resolved text and never unresolved placeholders', () => {
  const url = whatsappUrl('+971 55 500 0001', 'Hello Ahmed,\nRoyal Cafe');
  assert.equal(url, 'https://wa.me/971555000001?text=Hello%20Ahmed%2C%0ARoyal%20Cafe');
  assert.equal(whatsappUrl('+971 55 500 0001', 'Hi {{contact.first_name}}'), '');
  assert.equal(whatsappUrl('', 'Hello'), '');
  assert.equal(hasUnresolved('Hello {{company.name}}'), true);
});
