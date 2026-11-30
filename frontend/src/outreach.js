export const hasUnresolved = (value) => /{{|}}/.test(value || '');

export function whatsappUrl(phone, message) {
  const number = (phone || '').replace(/[^0-9]/g, '');
  if (!number || !message?.trim() || hasUnresolved(message)) return '';
  return `https://wa.me/${number}?text=${encodeURIComponent(message)}`;
}

export function preferredTemplate(templates, channel, company, place) {
  const name = ((company?.name || place?.name || '') + ' ' + (company?.industry || place?.category || '')).toLowerCase();
  const website = company?.website || place?.website;
  const candidates = channel === 'whatsapp'
    ? /salon|beauty|hair/.test(name) ? ['Salon WhatsApp Introduction', 'WhatsApp Business Introduction']
      : [website ? 'WhatsApp Business Introduction' : 'WhatsApp Website Introduction', 'WhatsApp Business Introduction']
    : /salon|beauty|hair/.test(name) ? ['Salon Website Development', 'Salon Appointment Booking', 'General Business Introduction']
      : /restaurant|cafe|café|dining/.test(name) ? ['Restaurant Website Offer', 'General Business Introduction']
      : /retail|store|shop/.test(name) ? ['E-commerce Website Offer', 'General Business Introduction']
        : website ? ['Website Redesign Offer', 'SEO Services', 'General Business Introduction']
          : place?.website_availability === 'no_website_reported' ? ['Website Development Introduction', 'General Business Introduction']
            : ['General Business Introduction'];
  return candidates.map((candidate) => templates.find((template) => template.name === candidate && template.channel === channel)).find(Boolean)
    || templates.find((template) => template.channel === channel);
}
