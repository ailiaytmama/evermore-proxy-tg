import json
import unittest
from unittest.mock import patch
from selfwork_check import check

class TestCheck(unittest.TestCase):
    @patch('selfwork_check.http.client.HTTPSConnection')
    def test_check(self, connect):
        conn = connect.return_value
        response = conn.getresponse.return_value
        def run():
            return check('site','dummy','abc&d',18000)
        response.status = 200
        data = dict(order_id='abc&d', amount=18000, currency='RUB', status='succeeded')
        for change, expected in [({},'succeeded'),({'amount':180},'mismatch'),
                ({'amount':18000.0},'mismatch'),({'order_id':'x'},'mismatch'),
                ({'currency':'USD'},'mismatch'),({'status':'paid'},'unknown'),
                *[({'status':s},s) for s in ('pending','canceled','failed')]]:
            with self.subTest(change=change):
                response.read.return_value = json.dumps(data | change).encode()
                self.assertEqual(run(),expected)
        conn.request.assert_called_with('GET','/merchant/v1/status?order_id=abc%26d',
                                        headers={'Authorization':'Basic c2l0ZTpkdW1teQ=='})
        for code, expected in [(401,'unauthorized'),(403,'forbidden'),(404,'missing'),(302,'unknown'),(500,'unknown')]:
            response.status = code
            self.assertEqual(run(),expected)
        response.status = 200
        response.read.return_value = b'bad'
        with self.assertRaises(ValueError):
            run()
        self.assertEqual(conn.close.call_count, conn.request.call_count)
