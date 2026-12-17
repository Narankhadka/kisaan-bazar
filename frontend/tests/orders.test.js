import test from 'node:test';
import assert from 'node:assert/strict';
import { canAccept, canOrder, canPay, displayNumber, displayTotal, listingChanges, listingForm, orderTotal } from '../src/utils/orders.js';
import { errorKey } from '../src/api/feedback.js';
import { translations } from '../src/i18n/translations.js';

const listing = {
  crop: { id: 4 }, inventory_version: 0, asking_price: '25.00',
  quantity_kg: '0.50', is_available: true, district: 'काठमाडौं',
};
const order = {
  status: 'PENDING', is_active: true, payment_status: 'UNPAID',
  quantity_kg: '0.50', total_amount: '12.81', asking_price: '25.00',
};

test('edits carry the original version including zero and omit untouched inventory', () => {
  const form = listingForm(listing);
  assert.deepEqual(listingChanges(listing, { ...form, crop_id: '4', description: 'new' }),
    { inventory_version: 0, description: 'new' });
  const sold = { ...listing, inventory_version: 3, quantity_kg: '0.00', is_available: false };
  assert.deepEqual(listingChanges(sold, { ...listingForm(sold), quantity_kg: '2.25' }),
    { inventory_version: 3, quantity_kg: '2.25' });
});

test('totals use the stored amount even when the current listing price differs', () => {
  assert.equal(orderTotal(order), '12.81');
  assert.equal(displayTotal(order, key => translations.en[key]), 'Rs.12.81');
  assert.equal(displayNumber('0.05'), '0.05');
  assert.equal(displayNumber('3.00'), '3');
});

test('unknown historical amounts never fall back to a listing price', () => {
  for (const total_amount of [null, undefined, '', '0.00', '-1', 'NaN']) {
    const old = { ...order, total_amount };
    assert.equal(canAccept(old, listing), false);
    assert.equal(canPay({ ...old, status: 'ACCEPTED' }), false);
    for (const lang of ['ne', 'en']) {
      assert.equal(displayTotal(old, key => translations[lang][key]), translations[lang]['order.unknown']);
    }
  }
});

test('only active pending orders with enough available stock can be accepted', () => {
  assert.equal(canAccept(order, listing), true);
  assert.equal(canAccept({ ...order, quantity_kg: '0.51' }, listing), false);
  assert.equal(canAccept({ ...order, is_active: false }, listing), false);
  for (const status of ['ACCEPTED', 'COMPLETED', 'REJECTED']) {
    assert.equal(canAccept({ ...order, status }, listing), false);
  }
  for (const unavailable of [{ ...listing, quantity_kg: '0.00' }, { ...listing, is_available: false }]) {
    assert.equal(canOrder(unavailable), false);
    assert.equal(canAccept(order, unavailable), false);
  }
});

test('payment is limited to active accepted unpaid orders and failed retries', () => {
  for (const status of ['PENDING', 'ACCEPTED', 'COMPLETED', 'REJECTED']) {
    for (const payment_status of ['PAID', 'UNPAID', 'FAILED', undefined]) {
      const candidate = { ...order, status, payment_status };
      assert.equal(canPay(candidate), status === 'ACCEPTED' && ['UNPAID', 'FAILED'].includes(payment_status));
      assert.equal(canPay({ ...candidate, is_active: false }), false);
    }
  }
});

test('Django stock, transition and payment errors have messages in both languages', () => {
  for (const [data, expected] of [
    [{ inventory_version: ['stale'] }, 'stock.stale'],
    [{ quantity_kg: 'Invalid quantity or insufficient stock.' }, 'stock.insufficient'],
    [{ quantity_kg: ['invalid'] }, 'stock.quantity'],
    [{ quantity_kg: 'Order total must be at least 0.01.' }, 'order.minimum'],
    [{ is_available: ['empty'] }, 'stock.restock'],
    [{ crop_id: ['ordered'] }, 'stock.crop'],
    [{ status: ['invalid'] }, 'order.changed'],
    [{ listing: 'Listing is unavailable.' }, 'stock.unavailable'],
    [{ detail: 'Historical price is unknown. Request a new order.' }, 'order.unknown'],
    [{ detail: 'Order amount is unknown. Payment cannot be initiated.' }, 'order.unknown'],
  ]) {
    assert.equal(errorKey({ response: { status: 400, data } }), expected);
    for (const lang of ['ne', 'en']) assert.ok(translations[lang][expected]);
  }
});
