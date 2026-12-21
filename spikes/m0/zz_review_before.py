import sys, tempfile, pathlib, importlib.util
sys.path.insert(0, str(pathlib.Path(__file__).parent / "tests"))
REPO = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("lt_transcriber", REPO / "recorder" / "src" / "transcriber.py")
T = importlib.util.module_from_spec(spec); sys.modules["lt_transcriber"] = T; spec.loader.exec_module(T)
T.pm_date_yes = lambda t: False
import test_date_forms_pb286 as M
for n in ["test_ac_date_forms_fire_on_both_sheets_and_the_limit", "test_a_short_yes_with_a_deadline_spends_the_dates_point",
          "test_a_short_answer_that_commits_to_nothing_keeps_the_point", "test_the_clients_short_yes_is_not_the_pms_promise"]:
    try:
        getattr(M, n)(T, pathlib.Path(tempfile.mkdtemp())); print("PASS", n)
    except AssertionError as e:
        print("FAIL", n, e)
