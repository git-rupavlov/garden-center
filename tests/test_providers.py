"""Deterministic provider contract tests. No external network required."""
import gzip,json,unittest
from datetime import date
from unittest.mock import patch,MagicMock
from fastapi import HTTPException
import external,weather
class ProviderContracts(unittest.TestCase):
    def setUp(self):
        weather.cache.clear()
    def test_open_meteo_response_and_cache(self):
        payload={"hourly":{"time":["2024-01-01T00:00"],"temperature_2m":[5]},"hourly_units":{"temperature_2m":"°C"}}
        with patch("weather.urlopen") as open_url:
            open_url.return_value.__enter__.return_value=__import__("io").BytesIO(json.dumps(payload).encode())
            self.assertEqual(weather.fetch(weather.ARCHIVE,{"latitude":0}),payload)
            self.assertEqual(weather.fetch(weather.ARCHIVE,{"latitude":0}),payload)
            self.assertEqual(open_url.call_count,1)
    def test_bad_weather_response(self):
        with patch("weather.urlopen") as u:
            u.return_value.__enter__.return_value=__import__("io").BytesIO(b'{}')
            with self.assertRaises(HTTPException):weather.fetch(weather.ARCHIVE,{})
    def test_nasa_utc_and_missing_value(self):
        raw={"header":{"fill_value":-999},"properties":{"parameter":{"T2M":{"2024010100":-999}}}}
        with patch("external.location",return_value={"latitude":42,"longitude":23}),patch("external.download",return_value=json.dumps(raw).encode()) as download,patch("external.store",return_value={"id":1}) as store:
            self.assertEqual(external.nasa("fixture",date(2024,1,1),date(2024,1,1)),{"id":1})
            self.assertIn("time-standard=UTC",download.call_args.args[0])
            self.assertEqual(store.call_args.args[5]["fill_value"],-999)
    def test_station_csv(self):
        raw=gzip.compress(b"time,temp\n2024-01-01 00:00:00,3.2\n")
        with patch("external.location"),patch("external.download",return_value=raw),patch("external.store",return_value={"id":2}) as store:
            self.assertEqual(external.meteostat("fixture","10637",2024),{"id":2})
            self.assertEqual(store.call_args.args[6]["rows"][0]["temp"],"3.2")
    def test_provider_outage(self):
        with patch("external.urlopen",side_effect=OSError("unavailable")):
            with self.assertRaises(HTTPException) as e:external.download("https://example.invalid")
            self.assertEqual(e.exception.status_code,502)
if __name__=="__main__":unittest.main()
