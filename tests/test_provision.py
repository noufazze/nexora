import unittest
from unittest.mock import Mock, patch
from app.provision import Provisioner
from fastapi import HTTPException


class ProvisionTests(unittest.TestCase):
    def setUp(self):
        self.p = Provisioner.__new__(Provisioner)
        self.p.node = 1
        self.p.owner = "owner@example.test"
        self.order = {"id": "abc", "name": "Test", "version": "Paper 1.21.4"}
        self.plan = {"ram": 2, "disk": 15, "cpu": 1}

    def test_recovery(self):
        self.p.req = Mock(return_value={"attributes": {"identifier": "12345678"}})
        self.assertEqual(self.p.create(self.order, self.plan)["identifier"], "12345678")
        self.p.req.assert_called_once_with("GET", "servers/external/nexora-abc", missing=True)

    @patch("app.provision.configured_payload", return_value={
        "egg": 2, "docker_image": "example-image", "startup": "java -jar server.jar",
        "environment": {"MINECRAFT_VERSION": "1.21.4"},
    })
    def test_create(self, configured):
        self.p.pages = Mock(side_effect=[
            [{"id": 1, "email": self.p.owner}],
            [{"node": 1, "limits": {"memory": 2048, "disk": 10000}}],
            [{"id": 3, "assigned": False}],
        ])
        self.p.req = Mock(side_effect=[
            None, {"attributes": {"memory": 4096, "disk": 30000}},
            {"attributes": {"identifier": "12345678"}},
        ])
        self.p.create(self.order, self.plan)
        configured.assert_called_once_with("Paper 1.21.4")
        payload = self.p.req.call_args.kwargs["json"]
        self.assertEqual(payload["allocation"]["default"], 3)
        self.assertEqual(payload["limits"]["memory"], 2048)
        self.assertEqual(payload["external_id"], "nexora-abc")
        self.assertEqual(payload["user"], 1)
        self.assertEqual(payload["egg"], 2)
        self.assertFalse(payload["start_on_completion"])

    def test_capacity_rejects_overbooking(self):
        self.p.capacity = Mock(return_value={"free_ram": 1024, "free_disk": 50000, "free_ports": 1})
        with self.assertRaises(HTTPException) as error:
            self.p.check_capacity(self.plan)
        self.assertEqual(error.exception.status_code, 409)
