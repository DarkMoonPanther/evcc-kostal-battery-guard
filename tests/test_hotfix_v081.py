#!/usr/bin/env python3
"""Hotfix 2026-11-14: isolated tests, no real EVCC or Modbus traffic."""
import os
os.environ.setdefault("BCG_STATE_DIR","/tmp/bcg-hotfix-tests-not-production")
os.environ.setdefault("BCG_EVCC_API_URL","http://127.0.0.1:7070/api")
os.environ.setdefault("BCG_VEHICLE_NAME","db:999")
import copy, json, math, tempfile, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from battery_control_guard import intelligent as ctrl,protection, recovery

def fakeK(reads):
    k=protection.Kostal.__new__(protection.Kostal)
    k.cfg=SimpleNamespace(max_reasonable_power_w=30000,readback_tolerance_w=50)
    k.bus=Mock()
    k.encode_float=Mock(return_value=[1,2])
    k.read_float=Mock(side_effect=reads)
    return k

def lp():
    return {"vehicleName":"db:999","effectivePlanId":1,
        "effectivePlanTime":"2026-11-14T05:15:00Z","effectivePlanSoc":85,
        "planActive":True,"charging":True,"connected":True,
        "vehicleSoc":69,"mode":"smart","alwaysCharge":"off","chargePower":9750,
        "vehicleClimaterActive":False,"minSocNotReached":False,
        "smartCostActive":False,"batteryBoost":False}

def session(state="battery"):
    l=lp()
    return {"source":"plan","planId":1,"planTime":l["effectivePlanTime"],
        "planSoc":85,"planKey":recovery.stable_plan_identity({"loadpoints":[l]}),
        "phase":state,"budgetKwh":1.744,"allowedTotalKwh":1.744,
        "spentKwh":0.633485643114,"lastSample":time.time()-5,
        "floorPct":10,"stopBy":time.time()+7200}

class KOSTALReadbackHotfix(unittest.TestCase):
    def test_example_7119_vs_7180_accepted_after_confirmation(self):
        k=fakeK([7119.1,7112.2])
        with patch.object(protection,"log") as log:
            self.assertAlmostEqual(k.write_float(1040,7180),7112.2,places=1)
            self.assertEqual(k.read_float.call_count,2)
            self.assertEqual(k.bus.write_multiple.call_count,1)
            self.assertIn("restrictive readback accepted",log.call_args.args[0])
    def test_example_7091_vs_7180_accepted(self):
        k=fakeK([7091.6,7093.9])
        with patch.object(protection,"log"):
            self.assertAlmostEqual(k.write_float(1040,7180),7093.9,places=1)
    def test_exact_readback_unchanged_one_read(self):
        k=fakeK([7180])
        self.assertEqual(k.write_float(1040,7180),7180)
        self.assertEqual(k.read_float.call_count,1)
    def test_small_within_50w_still_accepted(self):
        k=fakeK([7150])
        self.assertEqual(k.write_float(1040,7180),7150)
        self.assertEqual(k.read_float.call_count,1)
    def test_higher_than_allowed_still_fails_closed(self):
        k=fakeK([7231])
        with self.assertRaisesRegex(protection.ModbusError,"write verification failed"):
            k.write_float(1040,7180)
    def test_large_downward_deviation_not_silently_accepted(self):
        k=fakeK([6900])
        with self.assertRaises(protection.ModbusError):
            k.write_float(1040,7180)
    def test_first_restrictive_second_unsafe_fails(self):
        k=fakeK([7119,7310])
        with self.assertRaisesRegex(protection.ModbusError,"confirmation failed"):
            k.write_float(1040,7180)
    def test_first_restrictive_second_wildly_lower_fails(self):
        k=fakeK([7119,100])
        with self.assertRaises(protection.ModbusError):
            k.write_float(1040,7180)
    def test_1042_other_register_remains_strict(self):
        k=fakeK([40])
        with self.assertRaises(protection.ModbusError):
            k.write_float(1042,100)
    def test_out_of_range_command_never_writes(self):
        k=fakeK([])
        with self.assertRaises(ValueError):
            k.write_float(1040,30001)
        k.bus.write_multiple.assert_not_called()

class RecoveryHotfix(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"intelligent-session.json"
        self.path_patch=patch.object(ctrl,"STATE",self.path)
        self.path_patch.start()
        self.log_patch=patch.object(ctrl,"log")
        self.log_patch.start()
    def tearDown(self):
        self.path_patch.stop(); self.log_patch.stop()
        self.tmp.cleanup()
    def test_specific_imbalance_has_distinct_type(self):
        x={"batteryDischargeControl":False,"batteryMode":"normal",
           "batteryGridChargeActive":False,"batteryGridDischargeActive":False,
           "bufferSoc":0,"bufferStartSoc":0,"homePower":0,
           "battery":{"soc":22,"capacity":17.76,"power":120,
                      "devices":[{"minSoc":8}]},
           "pv":[{"power":0}],"grid":{"power":10285},
           "loadpoints":[lp()]}
        with self.assertRaises(ctrl.TransientMeterImbalance):
            ctrl.quality(x)
        x["homePower"]=10285+120-9750
        ctrl.quality(x)
        x["homePower"]="bad"
        with self.assertRaises(ValueError) as e:
            ctrl.quality(x)
        self.assertNotIsInstance(e.exception,ctrl.TransientMeterImbalance)
    def test_synthetic_meter_failure_replays_into_specific_exception(self):
        f={"carW":9800,"vehicleSocPct":60,"homeW":200,"batterySocPct":25,"batteryPowerW":100,"pvW":0,"gridW":7900}
        l=lp()
        l["chargePower"]=f["carW"]
        l["vehicleSoc"]=f["vehicleSocPct"]
        state={"batteryDischargeControl":False,"batteryMode":"normal",
            "batteryGridChargeActive":False,"batteryGridDischargeActive":False,
            "bufferSoc":0,"bufferStartSoc":0,"homePower":f["homeW"],
            "battery":{"soc":f["batterySocPct"],"capacity":17.76,
                "power":f["batteryPowerW"],"devices":[{"minSoc":8}]},
            "pv":[{"power":f["pvW"]}],"grid":{"power":f["gridW"]},
            "loadpoints":[l]}
        residual=f["gridW"]+f["pvW"]+f["batteryPowerW"]-f["carW"]-f["homeW"]
        self.assertAlmostEqual(residual,-2000.0,places=1)
        with self.assertRaises(ctrl.TransientMeterImbalance):
            ctrl.quality(state)

    def test_invalid_interval_debited_conservatively(self):
        s=session()
        s["lastSample"]=1000.0
        ctrl.pause_plan_for_meter_imbalance(s,1005.0)
        expected=20000*5/3600000
        self.assertEqual(s["phase"],"paused_measurement")
        self.assertAlmostEqual(s["spentKwh"],.633485643114+expected,places=7)
        self.assertAlmostEqual(s["uncertainDebitedKwh"],expected,places=6)
        self.assertEqual(s["budgetKwh"],1.744)
        self.assertEqual(s["allowedTotalKwh"],1.744)
        self.assertEqual(s["lastSample"],1005)
        self.assertEqual(json.loads(self.path.read_text())["phase"],"paused_measurement")
        ctrl.pause_plan_for_meter_imbalance(s,1010.0)
        self.assertAlmostEqual(s["uncertainDebitedKwh"],2*expected,places=5)
        self.assertEqual(s["phase"],"paused_measurement")
    def test_corrupted_overspent_ledger_must_never_be_reduced(self):
        s=session();s["spentKwh"]=1.745
        previous=s["spentKwh"]
        with self.assertRaisesRegex(ValueError,"accounting invalid"):
            ctrl.pause_plan_for_meter_imbalance(s,time.time())
        self.assertEqual(s["spentKwh"],previous)
    def test_long_fault_can_exhaust_not_reallocate(self):
        s=session()
        s["lastSample"]=1000
        ctrl.pause_plan_for_meter_imbalance(s,2000)
        self.assertEqual(s["phase"],"exhausted")
        self.assertEqual(s["reason"],"UNCERTAIN_METER_PERIOD_EXHAUSTED_BUDGET")
        self.assertAlmostEqual(s["spentKwh"],s["allowedTotalKwh"])
    def step(self,s,good=True,model=(2.0,30.0,20),soc=22,battery=600):
        l=lp()
        with patch.object(ctrl,"get_state",return_value={}),\
             patch.object(ctrl,"forecast",return_value=model),\
             patch.object(ctrl,"setstatus") as status:
            ctrl.plan_step(s,l,soc,17.76,700,battery,9750,0,9800,10)
            return status.call_args
    def test_59s_stable_not_yet_authorized(self):
        s=session("paused_measurement")
        s["validSince"]=time.time()-59
        q=self.step(s)
        self.assertEqual(s["phase"],"paused_measurement")
        self.assertIs(q.args[1],False)
    def test_60s_stable_can_resume_same_budget(self):
        s=session("paused_measurement")
        s["validSince"]=time.time()-62
        q=self.step(s)
        self.assertEqual(s["phase"],"battery")
        self.assertIs(q.args[1],True)
        self.assertLessEqual(s["allowedTotalKwh"],s["budgetKwh"])
        self.assertGreaterEqual(s["spentKwh"],.633485643114)
    def test_new_bad_sample_resets_stability(self):
        s=session("paused_measurement")
        s["validSince"]=time.time()-62
        ctrl.pause_plan_for_meter_imbalance(s,time.time())
        self.assertNotIn("validSince",s)
        self.assertEqual(s["phase"],"paused_measurement")
        q=self.step(s)
        self.assertIs(q.args[1],False)
    def test_budget_reduced_during_pause_never_reissued(self):
        s=session("paused_measurement")
        s["validSince"]=time.time()-62
        q=self.step(s,model=(.45,13,0))
        self.assertLess(s["allowedTotalKwh"],1.744)
        allowed=s["allowedTotalKwh"]
        self.step(s,model=(5,45,0))
        self.assertAlmostEqual(s["allowedTotalKwh"],allowed)
    def test_floor_close_locks_even_if_stable(self):
        s=session("paused_measurement");s["validSince"]=time.time()-70
        q=self.step(s,soc=12)
        self.assertEqual(s["phase"],"locked")
        self.assertIs(q.args[1],False)
    def test_climate_priority_prevents_resumption(self):
        s=session("paused_measurement");s["validSince"]=time.time()-70
        l=lp();l["vehicleClimaterActive"]=True
        with patch.object(ctrl,"setstatus") as status:
            ctrl.plan_step(s,l,22,17.76,700,600,9750,0,9800,10)
        self.assertEqual(s["phase"],"paused_priority")
        self.assertIs(status.call_args.args[1],False)
    def test_goal_change_terminates_session(self):
        s=session("paused_measurement")
        l=lp();l["effectivePlanSoc"]=90
        with patch.object(ctrl,"restore") as r:
            self.assertIsNone(ctrl.plan_step(s,l,22,17.76,700,600,9750,0,9800,10))
        r.assert_called_once()
    def test_no_battery_controller_modbus_or_evcc_posts(self):
        import inspect
        source=inspect.getsource(ctrl)
        self.assertIn("EVCC commands forbidden",source)
        self.assertNotIn("write_multiple(",source)


class FullControllerLoopHotfix(unittest.TestCase):
    """Execute run_once with fake EVCC and no public/network/Modbus actions."""
    def scripted_loop(self,second_error):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"intelligent-session.json"
            good={"optimizerAutomatic":False}
            valid=(good,(lp(),22,17.76,700,600,9750,0,9650))
            state_before=session()
            actions=[valid,second_error]
            slept=[0]
            statuses=[]
            def fake_sleep(t):
                slept[0]+=1
                if slept[0]>=2:ctrl.stop=True
            def status_sink(phase,perm,**kw):
                statuses.append((phase,perm,kw))
            ctrl.stop=False
            try:
                with patch.object(ctrl,"STATE",path),\
                     patch.object(ctrl,"ARMED",True),\
                     patch.object(ctrl,"coherent_state",side_effect=actions),\
                     patch.object(ctrl,"read_effective_floor",return_value=10),\
                     patch.object(ctrl,"eligible_plan",return_value=state_before),\
                     patch.object(ctrl,"allocate_night_budget",side_effect=lambda p:p),\
                     patch.object(ctrl,"setstatus",side_effect=status_sink),\
                     patch.object(ctrl,"publish_status"),\
                     patch.object(ctrl,"restore") as restore,\
                     patch.object(ctrl,"log"),\
                     patch.object(ctrl.time,"sleep",side_effect=fake_sleep):
                    ctrl.run_once()
                return json.loads(path.read_text()),statuses,restore.call_args_list
            finally:
                ctrl.stop=False
    def test_meter_failure_pauses_preserving_same_session_without_second_budget(self):
        data,statuses,restore=self.scripted_loop(
            ctrl.TransientMeterImbalance("EVCC meter imbalance"))
        self.assertEqual(data["phase"],"paused_measurement")
        self.assertEqual(data["budgetKwh"],1.744)
        self.assertEqual(data["planId"],1)
        self.assertGreater(data["uncertainDebitedKwh"],0)
        self.assertFalse(statuses[-1][1])
        self.assertNotIn("CONTROL_ERROR",[str(call) for call in restore])
        self.assertEqual(len(restore),1) # only the test's simulated shutdown
        self.assertEqual(restore[0].args[1],"SHUTDOWN")
    def test_non_meter_failure_remains_hard_locked(self):
        data,statuses,restore=self.scripted_loop(
            ValueError("KOSTAL 1042 missing or stale"))
        self.assertEqual(data["phase"],"locked")
        self.assertEqual(data["reason"],"CONTROL_ERROR")
        self.assertFalse(statuses[-1][1])
        self.assertEqual(len(restore),1)
        self.assertEqual(restore[0].args[1],"CONTROL_ERROR")


if __name__=="__main__":unittest.main(verbosity=2)
