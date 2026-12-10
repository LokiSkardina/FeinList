import threading
import unittest
from unittest.mock import MagicMock

from feinlist.catalog_http import CatalogError, HTTPSClient

URL="https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/10/library_capsule_2x.jpg"


class ArtworkTransportTests(unittest.TestCase):
    def test_head_checks_bounded_headers_without_reading_a_body(self):
        client=HTTPSClient();response=MagicMock()
        response.headers={"Content-Type":"image/jpeg","Content-Length":"1000"}
        response.__enter__.return_value=response
        client._opener=MagicMock();client._opener.open.return_value=response
        result=client.request("steam",URL,image=True,head=True,timeout=4)
        self.assertEqual(result,{"content_type":"image/jpeg","content_length":1000})
        self.assertEqual(client._opener.open.call_args.kwargs["timeout"],4)
        self.assertEqual(client._opener.open.call_args.args[0].get_method(),"HEAD")
        response.read.assert_not_called()

    def test_cancel_while_waiting_for_transport_lock_makes_no_request(self):
        client=HTTPSClient();client._opener=MagicMock();cancel=threading.Event();errors=[]
        client._locks["images"].acquire()
        def request():
            try:client.request("steam",URL,image=True,cancel=cancel.is_set)
            except CatalogError as error:errors.append(error.code)
        worker=threading.Thread(target=request);worker.start();cancel.set();worker.join(2)
        client._locks["images"].release()
        self.assertFalse(worker.is_alive());self.assertEqual(errors,["cancelled"])
        client._opener.open.assert_not_called()

    def test_oversized_head_is_rejected_without_reading(self):
        client=HTTPSClient();response=MagicMock();response.headers={"Content-Type":"image/jpeg","Content-Length":str(11*1024*1024)}
        response.__enter__.return_value=response;client._opener=MagicMock();client._opener.open.return_value=response
        with self.assertRaises(CatalogError) as error:client.request("steam",URL,image=True,head=True)
        self.assertEqual(error.exception.code,"response_size");response.read.assert_not_called()

    def test_partial_reads_allow_cancellation_without_waiting_for_a_full_block(self):
        client=HTTPSClient();cancel=threading.Event();response=MagicMock()
        response.headers={"Content-Type":"image/jpeg"};response.__enter__.return_value=response
        def partial(_):cancel.set();return b"partial"
        response.read1.side_effect=partial;client._opener=MagicMock();client._opener.open.return_value=response
        with self.assertRaises(CatalogError) as error:client.request("steam",URL,image=True,cancel=cancel.is_set,timeout=4)
        self.assertEqual(error.exception.code,"cancelled")
        self.assertEqual(response.read1.call_count,1);response.read.assert_not_called()

    def test_timeout_after_stop_is_reported_as_cancellation(self):
        client=HTTPSClient();cancel=threading.Event();client._opener=MagicMock()
        def timeout(*args,**kwargs):cancel.set();raise TimeoutError()
        client._opener.open.side_effect=timeout
        with self.assertRaises(CatalogError) as error:client.request("steam",URL,image=True,cancel=cancel.is_set,timeout=4)
        self.assertEqual(error.exception.code,"cancelled")
