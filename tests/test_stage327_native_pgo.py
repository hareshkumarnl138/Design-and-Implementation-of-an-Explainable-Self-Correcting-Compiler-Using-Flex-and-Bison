import os,shutil,tempfile,unittest
from pathlib import Path
from diagnosis.stage327_native_pgo import collect_native_profile,benchmark_native_cost_model,NativeProfileError
@unittest.skipUnless(shutil.which("gcc") or shutil.which("cc"),"native C compiler unavailable")
class Stage327NativeTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.source=Path(self.tmp.name)/"sample.c"
  self.source.write_text("#include <stdio.h>\nstatic int work(int n){int s=0;for(int i=0;i<n;i++)s+=i;return s;}\nint main(void){printf(\"%d\\n\",work(1000));return 0;}\n")
 def tearDown(self):self.tmp.cleanup()
 @unittest.skipIf(os.name == "nt", "GCC gcda profile generation is not supported by this MinGW Windows environment")
 def test_native_profile_generated_and_consumed(self):
  r=collect_native_profile(self.source,native_compiler="gcc" if shutil.which("gcc") else "cc")
  self.assertTrue(r["ok"]);self.assertGreater(r["profile_file_count"],0);self.assertTrue(r["profile_data_consumed"])
 def test_cost_model_benchmarks_and_selects_candidate(self):
  r=benchmark_native_cost_model(self.source,native_compiler="gcc" if shutil.which("gcc") else "cc",optimizations=(0,2),repetitions=2,hardware_counters=False)
  self.assertIn(r["selected_candidate"],("-O0","-O2"));self.assertEqual(len(r["candidates"]),2);self.assertTrue(all(x["median_ms"]>0 for x in r["candidates"]))
 def test_missing_source_rejected(self):
  with self.assertRaises(NativeProfileError):collect_native_profile(Path(self.tmp.name)/"missing.c")
if __name__=="__main__":unittest.main()
