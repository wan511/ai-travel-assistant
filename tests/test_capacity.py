import unittest

from backend.app.capacity import CapacityGate


class CapacityGateTests(unittest.TestCase):
    def test_gate_rejects_work_above_its_capacity_and_recovers_after_release(self):
        gate = CapacityGate(2)
        self.assertTrue(gate.try_acquire())
        self.assertTrue(gate.try_acquire())
        self.assertFalse(gate.try_acquire())
        self.assertEqual(gate.active, 2)
        gate.release()
        self.assertTrue(gate.try_acquire())
        gate.release()
        gate.release()
        self.assertEqual(gate.active, 0)

    def test_unbalanced_release_is_detected(self):
        gate = CapacityGate(1)
        with self.assertRaises(RuntimeError):
            gate.release()


if __name__ == "__main__":
    unittest.main()
