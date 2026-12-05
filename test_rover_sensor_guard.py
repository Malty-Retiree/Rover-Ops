import unittest
from rover_sensor_guard import Gate,LIMITS

class InterlockTests(unittest.TestCase):
 def feed(self,g,t,skip=None,stamp_age=0):
  for key in LIMITS:
   if key!=skip:g.observe(key,t,stamp_age)
  g.tick(t)
 def ready(self):
  g=Gate(stable_seconds=1);self.feed(g,100);self.feed(g,101.1)
  self.assertTrue(g.arm(101.1)[0]);return g
 def test_startup_and_charging_hold_block_motion(self):
  g=self.ready();self.assertEqual(g.command(.25,.2,101.1,True),(0,0))
  self.assertFalse(g.arm(101.1,True)[0]);self.assertEqual(g.mode,'FAULT')
 def test_each_source_loss_latches_and_recovery_does_not_rearm(self):
  for source,limit in LIMITS.items():
   g=self.ready();t=101.1+limit+.1;self.feed(g,t,skip=source)
   self.assertEqual(g.command(.25,.35,t),(0,0),source);self.assertEqual(g.mode,'FAULT')
   self.feed(g,t+.1);self.assertEqual(g.command(.25,0,t+.1),(0,0))
   self.feed(g,t+1.2);self.assertTrue(g.arm(t+1.2)[0])
 def test_delayed_frames_and_bad_clock_do_not_count_as_healthy(self):
  for age in [10,-5,float('nan')]:
   g=Gate();self.feed(g,100,stamp_age=age);self.assertFalse(g.arm(110)[0])
 def test_commands_are_bounded_and_nonfinite_commands_trip(self):
  g=self.ready();self.assertEqual(g.command(2,2,101.1),(.25,.35))
  self.assertEqual(g.command(-2,-2,101.1),(-.1,-.35))
  self.assertEqual(g.command(float('nan'),0,101.1),(0,0));self.assertEqual(g.mode,'FAULT')
 def test_restart_is_disarmed_and_explicit_disarm_stops(self):
  g=self.ready();g.disarm();self.assertEqual(g.command(.25,0,101.1),(0,0))
  self.assertEqual(Gate().mode,'DISARMED')
 def test_stable_window_resets_after_fault(self):
  g=self.ready();g.tick(110);self.feed(g,111);self.assertFalse(g.arm(111)[0])
  self.feed(g,112.1);self.assertTrue(g.arm(112.1)[0])

if __name__=='__main__':unittest.main()
