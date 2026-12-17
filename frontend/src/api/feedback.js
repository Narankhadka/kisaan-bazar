// Only translate known fields and statuses. Never render raw server output.
const fields = {
  inventory_version: 'stock.stale', quantity_kg: 'stock.quantity',
  is_available: 'stock.restock', asking_price: 'stock.price',
  listing: 'stock.unavailable', crop_id: 'stock.crop', status: 'order.changed',
  current_password: 'auth.wrong_password', confirm_password: 'reg.err_confirm',
  new_password: 'auth.password_rules', password: 'auth.password_rules',
  district: 'reg.err_district', full_name: 'auth.name', email: 'reg.err_email_invalid',
  profile_photo: 'auth.photo', phone: 'auth.phone', municipality: 'auth.municipality',
  business_type: 'auth.business', address: 'auth.address',
  id_front_photo: 'auth.id_photo', id_back_photo: 'auth.id_photo',
};

export function errorKey(err) {
  const { status, data } = err.response || {};
  if (status === 400 && data && typeof data === 'object') {
    if (data.detail === 'Order must be ACCEPTED before payment.' ||
        data.detail === 'Order is already paid.') return 'order.changed';
    if (data.detail === 'Historical price is unknown. Request a new order.' ||
        data.detail === 'Order amount is unknown. Payment cannot be initiated.') return 'order.unknown';
    if (data.quantity_kg === 'Invalid quantity or insufficient stock.') return 'stock.insufficient';
    if (data.quantity_kg === 'Order total must be at least 0.01.') return 'order.minimum';
    const key = Object.keys(fields).find(field => Object.hasOwn(data, field));
    if (key) return fields[key];
  }
  return ({
    400: 'auth.invalid', 401: 'auth.expired', 403: 'auth.denied',
    404: 'auth.missing', 429: 'auth.limit', 503: 'auth.unavailable',
  })[status] || 'request.action_failed';
}

export function retrySeconds(value) {
  if (!value) return 0;
  const seconds = /^\d+$/.test(value) ? Number(value) : (Date.parse(value) - Date.now()) / 1000;
  return Number.isFinite(seconds) ? Math.max(0, Math.ceil(seconds)) : 0;
}

export function safeNext(value) {
  if (!value || value.includes('\\') || [...value].some(c => c.charCodeAt(0) < 32)) return null;
  const path = value.split(/[?#]/)[0];
  return ['/', '/prices', '/listings', '/listings/new', '/profile', '/dashboard',
    '/buyer-dashboard', '/admin-panel', '/contact', '/about', '/verify-phone'].includes(path)
    ? value : null;
}
