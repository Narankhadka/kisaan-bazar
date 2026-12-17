// Preserve the server's decimal strings, including fractional kg and paisa.
export function displayNumber(value) {
  return String(value ?? '').replace(/\.00$/, '');
}

export function orderTotal(order) {
  const amount = order.total_amount;
  return /^\d+(\.\d{1,2})?$/.test(amount) && Number(amount) > 0 ? String(amount) : null;
}

export function displayTotal(order, t) {
  const amount = orderTotal(order);
  return amount ? t('currency') + amount : t('order.unknown');
}

export function canPay(order) {
  return order.is_active === true && order.status === 'ACCEPTED' &&
    ['UNPAID', 'FAILED'].includes(order.payment_status) && orderTotal(order) !== null;
}

export function canOrder(listing) {
  return listing.is_available === true && Number(listing.quantity_kg) > 0;
}

export function canAccept(order, listing) {
  // A missing listing may just be on another page. The backend checks stock again.
  return order.is_active === true && order.status === 'PENDING' && orderTotal(order) !== null &&
    (!listing || (canOrder(listing) && Number(order.quantity_kg) <= Number(listing.quantity_kg)));
}

export function listingForm(listing) {
  return {
    crop_id: listing?.crop?.id ?? listing?.crop ?? '',
    quantity_kg: listing?.quantity_kg ?? '',
    asking_price: listing?.asking_price ?? '',
    district: listing?.district ?? '',
    description: listing?.description ?? '',
  };
}

export function listingChanges(original, form) {
  const initial = listingForm(original);
  const changes = { inventory_version: original.inventory_version };
  for (const key of Object.keys(initial)) {
    if (String(form[key]) !== String(initial[key])) changes[key] = form[key];
  }
  return changes;
}
