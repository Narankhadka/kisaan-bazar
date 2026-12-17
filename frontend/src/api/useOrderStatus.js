import { useState } from 'react';
import api from './axios';
import { errorKey } from './feedback';

export function useOrderStatus(setOrders, setListings) {
  const [busy, setBusy] = useState(false);
  const [orderError, setOrderError] = useState('');

  async function handleStatus(id, status) {
    if (busy) return;
    setBusy(true);
    setOrderError('');
    let failure;
    try {
      const { data } = await api.patch(`/orders/${id}/status/`, { status });
      setOrders(prev => prev.map(order => order.id === id
        ? { ...order, status: data.status } : order));
    } catch (err) {
      failure = err.response?.status === 404 ? 'order.changed' : errorKey(err);
      setOrderError(failure);
    }

    // A competing acceptance or cancellation can also change what is available.
    // Refresh reads independently and never repeat the status mutation.
    const reads = [
      api.get('/orders/my/').then(({ data }) => setOrders(data.results)),
    ];
    if (status === 'ACCEPTED' && setListings) {
      reads.push(api.get('/listings/my/').then(({ data }) => setListings(data.results)));
    }
    const results = await Promise.allSettled(reads);
    if (!failure && results.some(result => result.status === 'rejected')) {
      setOrderError('order.refresh_failed');
    }
    setBusy(false);
  }

  return { busy, orderError, handleStatus };
}
