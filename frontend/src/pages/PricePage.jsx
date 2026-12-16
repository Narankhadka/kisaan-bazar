import { useState, useEffect, useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import api from '../api/axios';
import PriceCard from '../components/PriceCard';
import PriceHistoryChart from '../components/PriceHistoryChart';
import Spinner from '../components/Spinner';
import { useLanguage } from '../context/LanguageContext';
import { toNepaliNum, translateToNepali } from '../utils/searchUtils';

export default function PricePage() {
  const { lang, t } = useLanguage();
  const [searchParams, setSearchParams] = useSearchParams();

  const query = searchParams.get('q') || '';
  const [draft, setDraft] = useState(null);
  const inputVal = draft ?? query;
  const search = translateToNepali(query.trim());
  const [response, setResponse] = useState(null);
  const [cat, setCat]                   = useState('');
  const [selectedPrice, setSelectedPrice] = useState(null);

  const loading = response?.search !== search || response?.cat !== cat;
  const prices = response?.prices || [];

  const CATEGORIES = [
    { key: '',          label: t('prices.all') },
    { key: 'VEGETABLE', label: `🥦 ${t('prices.vegetables')}` },
    { key: 'FRUIT',     label: `🍎 ${t('prices.fruits')}` },
    { key: 'OTHER',     label: `🌾 ${t('prices.other')}` },
  ];

  // Fetch whenever committed search term or category changes
  useEffect(() => {
    const controller = new AbortController();
    const params = { page_size: 100 };
    if (search) params.crop = search;
    if (cat)    params.category = cat;
    api.get('/prices/today/', { params, signal: controller.signal })
      .then(({ data }) => {
        if (!controller.signal.aborted) setResponse({ search, cat, prices: data.results || [] });
      })
      .catch(() => {
        if (!controller.signal.aborted) setResponse({ search, cat, error: true });
      });
    return () => controller.abort();
  }, [search, cat]);

  // The URL holds the submitted search. Only unsubmitted edits need a timer.
  const commitSearch = useCallback((raw) => {
    const term = raw.trim();
    setDraft(null);
    if (term !== query) setSearchParams(term ? { q: term } : {});
  }, [query, setSearchParams, setDraft]);

  useEffect(() => {
    if (draft === null) return;
    const timer = setTimeout(() => commitSearch(draft), 600);
    return () => clearTimeout(timer);
  }, [draft, commitSearch]);

  const handleSubmit = (e) => {
    e.preventDefault();
    commitSearch(inputVal);
  };

  const handleClear = () => commitSearch('');

  // Result count text
  const resultInfo = () => {
    if (response?.error) return t('request.load_failed');
    const n = prices.length;
    if (n === 0) {
      return lang === 'en' ? 'No results found' : 'कुनै नतिजा भेटिएन';
    }
    return t('prices.found', { n: lang === 'ne' ? toNepaliNum(n) : n });
  };

  return (
    <div className="pb-24 md:pb-10">
      {/* Header */}
      <div
        className="text-white"
        style={{ background: 'linear-gradient(160deg, #1a6b2e 0%, #2d9249 100%)' }}
      >
        <div className="max-w-screen-xl mx-auto px-4 md:px-8 pt-8 md:pt-10 pb-5">
          <h1 className="text-xl md:text-2xl font-bold mb-3">{t('prices.title')}</h1>
          <form onSubmit={handleSubmit} className="relative md:max-w-xl">
            <input
              type="text"
              value={inputVal}
              onChange={e => setDraft(e.target.value)}
              placeholder={t('prices.search')}
              className="w-full bg-white/20 border border-white/30 rounded-2xl px-4 py-2.5 pr-20 text-white placeholder-green-200 text-sm focus:outline-none focus:bg-white/30 transition-colors"
            />
            {inputVal && (
              <button
                type="button"
                onClick={handleClear}
                className="absolute right-10 top-1/2 -translate-y-1/2 text-white/60 hover:text-white text-lg leading-none transition-colors"
              >×</button>
            )}
            <button
              type="submit"
              className="absolute right-3 top-1/2 -translate-y-1/2 text-xl hover:scale-110 transition-transform"
            >🔍</button>
          </form>
        </div>
      </div>

      {/* Category tabs */}
      <div className="max-w-screen-xl mx-auto px-4 md:px-8">
        <div className="flex gap-2 py-3 overflow-x-auto scrollbar-hide">
          {CATEGORIES.map(c => (
            <button
              key={c.key}
              onClick={() => setCat(c.key)}
              className="whitespace-nowrap px-4 py-1.5 rounded-full text-sm font-medium border transition-all"
              style={cat === c.key
                ? { backgroundColor: '#1a6b2e', color: 'white', borderColor: '#1a6b2e' }
                : { backgroundColor: 'white', color: '#374151', borderColor: '#d1d5db' }
              }
            >
              {c.label}
            </button>
          ))}
        </div>
      </div>

      <div className="max-w-screen-xl mx-auto px-4 md:px-8">
        {loading ? (
          <Spinner />
        ) : prices.length === 0 ? (
          <div className="text-center py-16 text-gray-400">
            <div className="text-4xl mb-3">🌿</div>
            <p className="font-medium text-gray-500">{resultInfo()}</p>
            {(search || cat) && (
              <button
                onClick={() => { handleClear(); setCat(''); }}
                className="mt-4 text-xs px-4 py-2 rounded-full border border-gray-300 hover:border-green-600 hover:text-green-700 transition-colors"
              >
                {lang === 'en' ? 'Clear filters' : 'फिल्टर हटाउनुस्'}
              </button>
            )}
          </div>
        ) : (
          <>
            <p className="text-xs text-gray-500 mb-3">{resultInfo()}</p>
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-3">
              {prices.map(p => (
                <PriceCard key={p.id} price={p} highlight={inputVal} onClick={setSelectedPrice} />
              ))}
            </div>
          </>
        )}
      </div>

      {/* Price history modal */}
      {selectedPrice && (
        <div className="fixed inset-0 z-50 flex items-end md:items-center justify-center">
          <div className="absolute inset-0 bg-black/40" onClick={() => setSelectedPrice(null)} />
          <div className="relative bg-white rounded-t-3xl md:rounded-3xl w-full md:max-w-lg max-h-[92vh] overflow-y-auto shadow-2xl modal-slide-up">
            <div className="flex items-center justify-between px-5 py-4 border-b border-gray-100 sticky top-0 bg-white rounded-t-3xl md:rounded-t-3xl z-10">
              <div className="flex items-center gap-2.5">
                <span className="text-2xl">{selectedPrice.crop?.emoji}</span>
                <div>
                  <h3 className="font-bold text-gray-800 leading-tight">
                    {lang === 'en'
                      ? (selectedPrice.crop?.name_english || selectedPrice.crop?.name_nepali)
                      : selectedPrice.crop?.name_nepali}
                  </h3>
                  <p className="text-xs text-gray-400">{t('chart.price_history')}</p>
                </div>
              </div>
              <button
                onClick={() => setSelectedPrice(null)}
                className="text-gray-400 text-xl w-8 h-8 flex items-center justify-center rounded-full hover:bg-gray-100 transition-colors"
              >
                ✕
              </button>
            </div>
            <div className="px-5 py-4">
              <PriceHistoryChart cropId={selectedPrice.crop?.id} />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
