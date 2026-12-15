from datetime import datetime, timezone
import unittest
from unittest.mock import patch, Mock

import scanner as s


class ScannerDataTests(unittest.TestCase):
    def setUp(self):
        self.stock = [x for x in s.EGX33_SHARIAH_STOCKS if x['symbol'] == 'EFID']
        self.bar = datetime.fromisoformat('2026-12-15T14:00:00+02:00')
        self.now = datetime.fromisoformat('2026-12-15T14:15:00+02:00')
        self.data = dict(zip(s.TV_COLUMNS, [21.31, self.bar.timestamp(), .55, 53.1, 0., -.02, 21.20,
            datetime.fromisoformat('2026-12-15T10:00:00+02:00').timestamp(),
            datetime.fromisoformat('2026-12-14T10:00:00+02:00').timestamp(), 21.20, 'delayed_streaming_900']))

    def fetch(self):
        response = Mock()
        response.json.return_value = {'data': [{'s': 'EGX:EFID', 'd': [self.data[k] for k in s.TV_COLUMNS]}]}
        with patch.object(s.requests, 'post', return_value=response):
            return s.fetch_market_technicals(self.stock, 'egypt')

    def test_edita_previous_close_and_score_explanation(self):
        prices, meta = self.fetch()
        self.assertTrue(meta['ok'])
        price = prices['EFID']
        self.assertEqual((price['changePct'], price['baseline_session'], price['price_session']), (.52, '2026-12-14', '2026-12-15'))
        self.assertTrue(price['price_delayed'])
        rows = s.build_rows(self.stock, prices, {'EFID': (19, 'مثال', 2)}, {'ok': True, 'failed': []}, True)
        self.assertEqual(rows[0]['composite'], 97)
        self.assertEqual(rows[0]['scoreContributions'], {'base': 85, 'macd': 6, 'ema20': 4, 'rsi': 0, 'cap': 0, 'news': 2})
        text = '\n'.join(s.market_section(rows, meta, 'EGX'))
        for fragment in ('+0.52%', 'إغلاق 2026-12-14', 'بيانات متأخرة', 'تأثير الأخبار +2 نقطة'):
            self.assertIn(fragment, text)

    def test_real_zero_and_invalid_previous_close_are_distinct(self):
        self.assertEqual(s.session_change(21.20, self.bar, self.data, s.CAIRO_TZ, self.now)[1], 0.)
        for invalid in (None, 0, -1, float('nan')):
            self.data['close[1]'] = invalid
            self.assertEqual(s.session_change(21.31, self.bar, self.data, s.CAIRO_TZ, self.now), (None, None, None))

    def test_mismatched_same_day_and_future_timestamps(self):
        self.data['time'] = self.data['time[1]']
        self.assertIsNone(s.session_change(21.31, self.bar, self.data, s.CAIRO_TZ, self.now)[1])
        self.data['time'] = self.bar.timestamp()
        self.data['time[1]'] = self.bar.timestamp()
        self.assertIsNone(s.session_change(21.31, self.bar, self.data, s.CAIRO_TZ, self.now)[1])
        self.assertIsNone(s.candle_timestamp(self.now.timestamp() + 60, self.now))
        self.assertIsNone(s.session_change(21.31, self.bar, self.data, None, self.now)[1])

    def test_missing_technical_keeps_price_but_not_ranking(self):
        self.data.update({'Recommend.All|60': None, 'RSI|60': float('nan'), 'MACD.signal|60': None})
        prices, meta = self.fetch()
        rows = s.build_rows(self.stock, prices, {}, {'ok': True, 'failed': []}, True)
        self.assertEqual(rows[0]['price'], 21.31)
        self.assertIsNone(rows[0]['composite'])
        self.assertIsNone(rows[0]['band'])
        text = '\n'.join(s.market_section(rows, meta, 'EGX'))
        for fragment in ('الدرجة غير متاحة', 'MACD', '+0.52%'):
            self.assertIn(fragment, text)
        self.assertNotIn('EFID(', s.band_summary(rows))

    def test_no_news_partial_and_offline_are_distinct(self):
        prices, _ = self.fetch()
        no_news = s.build_rows(self.stock, prices, {}, {'ok': True, 'failed': []}, True)[0]
        partial = s.build_rows(self.stock, prices, {'EFID': (19, 'مثال', 1)}, {'ok': True, 'failed': ['A']}, True)[0]
        offline = s.build_rows(self.stock, prices, {'EFID': (19, 'مثال', 1)}, {'ok': False, 'failed': ['A']}, True)[0]
        self.assertEqual((no_news['newsCoverage'], partial['newsCoverage'], offline['newsCoverage']), ('full', 'partial', 'offline'))
        self.assertEqual((no_news['composite'], partial['composite'], offline['composite']), (95, 97, 95))
        self.assertIsNone(offline['newsScore'])

    def test_four_discrete_technical_adjustments_and_cap_are_unchanged(self):
        self.data.update({'RSI|60': 31, 'Recommend.All|60': -.4, 'MACD.macd|60': -1., 'EMA20|60': 22})
        self.assertEqual(s.score_technical(21.31, self.data)[0], 40)
        self.data.update({'Recommend.All|60': .6, 'MACD.macd|60': 1., 'EMA20|60': 21})
        result = s.score_technical(21.31, self.data)
        self.assertEqual(result[0], 98)
        self.assertEqual(result[3]['cap'], -2)
        self.data['RSI|60'] = 0
        self.assertEqual(s.score_technical(21.31, self.data)[0], 95)


if __name__ == '__main__':
    unittest.main()
