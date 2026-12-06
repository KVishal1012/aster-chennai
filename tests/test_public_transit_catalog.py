"""Public transit export preserves qualification boundaries and associations."""
from pathlib import Path
import json
import tempfile
import unittest
from public.transit_catalog import build_transit_catalog, corridor_name


class PublicTransitCatalogTests(unittest.TestCase):
    def test_corridors_are_identified_without_guessing_unknowns(self):
        cases={'MSB-TBM':'South Line','MSB-VLCY':'MRTS Line','MAS-GPD':'North Line','MAS-AJJ':'West Line','CGL-AJJ':'South West Line','UNKNOWN':None}
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(corridor_name({'route_id':'SRR-1','route_long_name':name}),expected)
        self.assertEqual(corridor_name({'route_id':'CMRL-141142','operator_id':'CMRL_P1','route_short_name':'SWN-SAP','route_long_name':'Wimco Nagar Metro - Airport'}),'Blue Line (C1)')
        self.assertEqual(corridor_name({'route_id':'CMRL-17201','operator_id':'CMRL_P1','route_short_name':'SCC-SMM','route_long_name':'Central Metro - St.Thomas Mount'}),'Green Line (C2)')
        self.assertIsNone(corridor_name({'route_id':'CMRL-999','operator_id':'CMRL_P1','route_short_name':'UNK','route_long_name':'Unknown'}))
        self.assertIsNone(corridor_name({'route_id':'MTC-1','route_long_name':'Velachery MRTS'}))

    def test_export_excludes_planned_unknown_stops_and_private_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'gtfs_routes.json').write_text(json.dumps([
                {'route_id':'SRR-1','route_long_name':'MSB-TBM','operator_id':'SRR','lifecycle':'operating','private_note':'do not publish'},
                {'route_id':'P2','operator_id':'CMRL_P2','lifecycle':'planned'},
            ]),encoding='utf-8')
            (root/'gtfs_stops.json').write_text(json.dumps([{'stop_id':'S1','stop_name':'A','stop_lat':13,'stop_lon':80,'operator_id':'SRR','private_note':'do not publish'}]),encoding='utf-8')
            (root/'gtfs_calendar.json').write_text(json.dumps([{'service_id':'WD','wednesday':1,'is_expired_against_utc_today':True}]),encoding='utf-8')
            (root/'gtfs_stop_departures.csv').write_text('stop_id,trip_id,route_id,service_id,lifecycle\nS1,T1,SRR-1,WD,operating\nS1,T1,SRR-1,WD,operating\nMISSING,T2,SRR-1,WD,operating\nS1,T3,P2,WD,planned\n',encoding='utf-8')
            catalog=build_transit_catalog(root)
            self.assertEqual(len(catalog['routes']),1)
            self.assertEqual(catalog['routes'][0]['services'],{'WD':['S1']})
            self.assertEqual(catalog['routes'][0]['scheduled_trips'],1)
            self.assertTrue(catalog['calendars'][0]['is_expired_against_utc_today'])
            self.assertNotIn('private_note',json.dumps(catalog))
            self.assertNotIn('P2',json.dumps(catalog))
            self.assertIn('unordered',catalog['disclosure'])

    def test_ordered_stops_sorted_by_departure_seconds(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'gtfs_routes.json').write_text(json.dumps([
                {'route_id': 'MTC-1', 'route_short_name': '21G', 'route_long_name': 'A to C', 'operator_id': 'MTC', 'lifecycle': 'operating'}
            ]), encoding='utf-8')
            (root / 'gtfs_stops.json').write_text(json.dumps([
                {'stop_id': 'S1', 'stop_name': 'Stop 1', 'stop_lat': 13.01, 'stop_lon': 80.21, 'operator_id': 'MTC'},
                {'stop_id': 'S2', 'stop_name': 'Stop 2', 'stop_lat': 13.02, 'stop_lon': 80.22, 'operator_id': 'MTC'},
                {'stop_id': 'S3', 'stop_name': 'Stop 3', 'stop_lat': 13.03, 'stop_lon': 80.23, 'operator_id': 'MTC'},
            ]), encoding='utf-8')
            (root / 'gtfs_calendar.json').write_text(json.dumps([
                {'service_id': 'WD', 'wednesday': 1, 'is_expired_against_utc_today': False}
            ]), encoding='utf-8')
            (root / 'gtfs_stop_departures.csv').write_text(
                'stop_id,trip_id,route_id,service_id,lifecycle,departure_seconds\n'
                'S3,T_FULL,MTC-1,WD,operating,36600\n'
                'S1,T_FULL,MTC-1,WD,operating,36000\n'
                'S2,T_FULL,MTC-1,WD,operating,36300\n'
                'S1,T_SHORT,MTC-1,WD,operating,40000\n',
                encoding='utf-8',
            )
            catalog = build_transit_catalog(root)
            self.assertEqual(catalog['routes'][0]['ordered_stops'], ['S1', 'S2', 'S3'])
            self.assertIn('unordered', catalog['disclosure'])

if __name__=='__main__':
    unittest.main()
