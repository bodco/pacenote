"""PB-122 engine-T4: the sync exclusion matcher (spec 1A.5) and the path-based cloud-folder detection (spec 4.6).

Pure functions on relative POSIX paths and integer sizes; nothing is written to disk. Example names are American only."""
import unicodedata

import pytest

from livetips_m0.sx3 import exclusions as X

MB = X.MB


def cfg(*extra, **kw):
    return X.default_config(extra_patterns=extra, **kw)


# ------------------------------------------------------------------ the matcher: the failing-first cases of the row

def test_aws_logs_folder_matches_at_any_depth():
    c = X.Exclusions(["aws-logs/"])
    assert c.decide("aws-logs/a.txt", 1) == "aws-logs/"
    assert c.decide("deep/er/aws-logs/x/y.txt", 1) == "aws-logs/"
    assert c.decide("aws-logs.txt", 1) is None            # a file, not the folder
    assert c.decide("my-aws-logs/a.txt", 1) is None       # another folder name


def test_presentments_csv_is_anchored_and_does_not_cross_slash():
    c = X.Exclusions(["presentments/*.csv"])
    assert c.decide("presentments/jan.csv", 1) == "presentments/*.csv"
    assert c.decide("Presentments/JAN.CSV", 1) == "presentments/*.csv"       # case-insensitive
    assert c.decide("presentments/sub/jan.csv", 1) is None                   # `*` stops at a slash
    assert c.decide("other/presentments/jan.csv", 1) is None                 # a slash anchors it to the root
    assert c.decide("presentments/jan.txt", 1) is None


def test_double_star():
    c = X.Exclusions(["presentments/**/*.csv", "a/**", "**/tmp/x.txt"])
    assert c.decide("presentments/jan.csv", 1) == "presentments/**/*.csv"
    assert c.decide("presentments/a/b/jan.csv", 1) == "presentments/**/*.csv"
    assert c.decide("a/b/c.txt", 1) == "a/**"
    assert c.decide("a", 1) is None
    assert c.decide("z/tmp/x.txt", 1) == "**/tmp/x.txt"
    assert c.decide("tmp/x.txt", 1) == "**/tmp/x.txt"


def test_size_limits_are_strictly_greater_than():
    c = X.default_config()
    assert c.decide("big.bin", 201 * MB) == X.RULE_FILE_SIZE
    assert c.decide("edge.bin", 200 * MB) is None
    assert c.decide("a.zip", 51 * MB) == X.RULE_ARCHIVE_SIZE
    assert c.decide("a.ZIP", 51 * MB) == X.RULE_ARCHIVE_SIZE
    assert c.decide("edge.zip", 50 * MB) is None
    assert c.decide("a.txt", 51 * MB) is None                # not an archive
    assert c.decide("a.tar.gz", 51 * MB) == X.RULE_ARCHIVE_SIZE
    assert c.decide("a.zip", 250 * MB) == X.RULE_ARCHIVE_SIZE   # the archive rule is checked first, then the file rule
    assert c.decide("x.bin", None) is None                   # size is optional (patterns only)


def test_size_limits_are_parameters():
    c = X.default_config(exclude_archive_mb=10, exclude_file_mb=20)
    assert c.decide("a.zip", 11 * MB) == X.RULE_ARCHIVE_SIZE
    assert c.decide("a.bin", 21 * MB) == X.RULE_FILE_SIZE
    off = X.default_config(exclude_archive_mb=None, exclude_file_mb=None)
    assert off.decide("a.zip", 900 * MB) is None


# ------------------------------------------------------------------ protection of Pacenote's own data

REC = "video/2026-11-18-1512-pacenote-sync.recording.mp4"
META = "video/2026-11-18-1512-pacenote-sync.recording.json"


@pytest.mark.parametrize("extra", [(), ("video/",), ("*.mp4",), ("video/*", "*.json", "**")])
def test_recordings_are_never_excluded(extra):
    c = cfg(*extra)
    assert c.decide(REC, 900 * MB, protected=True) is None
    assert c.decide(META, 1, protected=True) is None
    # a recording-named file without its listing is classified `own`, but it is still protected by its name
    assert X.is_protected(REC)
    assert X.is_protected("video/2026-11-18-1512-pacenote-sync.recording-2.m4a")
    assert c.decide(REC, 900 * MB, protected=X.is_protected(REC)) is None


def test_a_big_non_recording_file_in_video_is_the_persons_own():
    c = X.default_config()
    assert not X.is_protected("video/holiday.mp4")
    assert c.decide("video/holiday.mp4", 300 * MB) == X.RULE_FILE_SIZE
    assert not X.is_protected("other/2026-11-18-1512-pacenote-sync.recording.mp4")


# ------------------------------------------------------------------ defaults are data

def test_defaults_are_ordinary_editable_patterns():
    d = X.SYNC_EXCLUDE_DEFAULTS
    assert d["exclude_archive_mb"] == 50 and d["exclude_file_mb"] == 200
    for p in ("logs/", "log/", ".git/", "node_modules/", "__pycache__/", "*.log", "*.log.*", ".DS_Store"):
        assert p in d["patterns"]
    for e in (".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".dmg", ".iso"):
        assert e in d["archive_exts"]
    c = X.default_config()
    for rel, rule in (("logs/a.txt", "logs/"), ("src/Log/a.txt", "log/"), ("a/b/.git/config", ".git/"),
                      ("web/node_modules/x/index.js", "node_modules/"), ("app.log", "*.log"),
                      ("app.log.1", "*.log.*"), ("docs/.DS_Store", ".DS_Store"), ("a/__pycache__/m.pyc", "__pycache__/")):
        assert c.decide(rel, 1) == rule, rel
    assert c.decide("notes/catalog.txt", 1) is None


def test_default_config_does_not_share_state_and_restore_works():
    a = X.default_config(extra_patterns=["aws-logs/"])
    b = X.default_config()
    assert "aws-logs/" in a.patterns and "aws-logs/" not in b.patterns
    a.patterns.remove("logs/")
    assert "logs/" in X.default_config().patterns
    assert "logs/" in X.SYNC_EXCLUDE_DEFAULTS["patterns"]


def test_config_round_trips_as_json():
    c = X.default_config(extra_patterns=["aws-logs/"], exclude_file_mb=100)
    c2 = X.Exclusions.from_dict(c.to_dict())
    assert c2.to_dict() == c.to_dict() and c2.decide("aws-logs/a", 1) == "aws-logs/"


# ------------------------------------------------------------------ the dangerous direction: never under-match

def test_unicode_normalization_and_case():
    c = X.Exclusions(["café/", "STRASSE/x.txt"])
    nfd = unicodedata.normalize("NFD", "café/menu.txt")
    assert nfd != "café/menu.txt"
    assert c.decide(nfd, 1) == "café/"
    assert c.decide("CAFÉ/menu.txt", 1) == "café/"
    assert c.decide("strasse/x.txt", 1) == "STRASSE/x.txt"
    assert c.decide("straße/x.txt", 1) == "STRASSE/x.txt"       # casefold, not lower


def test_from_dict_missing_limits_fall_back_to_defaults_only_null_disables():
    c = X.Exclusions.from_dict({"patterns": ["aws-logs/"]})
    assert c.decide("big.bin", 900 * MB) == X.RULE_FILE_SIZE and c.decide("a.zip", 60 * MB) == X.RULE_ARCHIVE_SIZE
    off = X.Exclusions.from_dict({"patterns": [], "exclude_archive_mb": None, "exclude_file_mb": None})
    assert off.decide("big.bin", 900 * MB) is None


def test_newline_in_a_folder_name_does_not_hide_a_match():
    c = X.Exclusions(["logs/", "a/*.csv"])
    assert c.decide("odd\nname/logs/a.txt", 1) == "logs/"
    assert c.decide("a/x\ny.csv", 1) == "a/*.csv"


def test_backslash_in_a_pattern_is_a_separator():
    c = X.Exclusions(["presentments\\*.csv", "aws-logs\\"])
    assert c.decide("presentments/jan.csv", 1) == "presentments\\*.csv"
    assert c.decide("x/aws-logs/a", 1) == "aws-logs\\"


@pytest.mark.parametrize("bad", ["", "   ", "/", "//", "#comment", "\\"])
def test_empty_or_comment_patterns_match_nothing(bad):
    c = X.Exclusions([bad])
    assert c.decide("a.txt", 1) is None and c.decide("a/b.txt", 1) is None


def test_no_negation_a_bang_is_literal():
    c = X.Exclusions(["!keep.txt"])
    assert c.decide("keep.txt", 1) is None
    assert c.decide("!keep.txt", 1) == "!keep.txt"


def test_leading_slash_anchors_and_question_mark():
    c = X.Exclusions(["/build/", "doc?.txt"])
    assert c.decide("build/a", 1) == "/build/"
    assert c.decide("sub/build/a", 1) is None
    assert c.decide("sub/doc1.txt", 1) == "doc?.txt"
    assert c.decide("doc12.txt", 1) is None


def test_regex_metacharacters_in_a_pattern_are_literal():
    c = X.Exclusions(["a+b(1).txt", "[x].txt"])
    assert c.decide("a+b(1).txt", 1) == "a+b(1).txt"
    assert c.decide("aab1.txt", 1) is None
    assert c.decide("[x].txt", 1) == "[x].txt"


def test_first_match_wins_in_list_order():
    c = X.Exclusions(["*.csv", "presentments/"])
    assert c.decide("presentments/a.csv", 1) == "*.csv"
    assert c.decide("presentments/a.txt", 1) == "presentments/"


def test_matches_pattern_answers_for_already_uploaded_paths():
    paths = ["aws-logs/a.txt", "docs/a.txt", "x/aws-logs/b.txt"]
    assert X.matches_pattern("aws-logs/", paths[0]) and not X.matches_pattern("aws-logs/", paths[1])
    assert [p for p in paths if X.matches_pattern("aws-logs/", p)] == [paths[0], paths[2]]


# ------------------------------------------------------------------ cloud folders by path (home given explicitly)

MAC = "/Users/you"   # the anonymization lint allows only /Users/you, me, example or Shared


@pytest.mark.parametrize("path,provider", [
    (f"{MAC}/Library/CloudStorage/GoogleDrive-mike@example.com/My Drive/Clients/Acme", "google_drive"),
    (f"{MAC}/Library/CloudStorage/OneDrive-Example/Work", "onedrive"),
    (f"{MAC}/Library/CloudStorage/Dropbox/Work", "dropbox"),
    (f"{MAC}/Library/CloudStorage/SomethingNew-Sync/Work", "file_provider"),
    (f"{MAC}/Library/Mobile Documents/com~apple~CloudDocs/Work", "icloud"),
    (f"{MAC}/Dropbox/Work", "dropbox"),
    (f"{MAC}/dropbox (Personal)/Work", "dropbox"),
    (f"{MAC}/Google Drive/Work", "google_drive"),
    (f"{MAC}/OneDrive - Example Inc/Work", "onedrive"),
    (f"{MAC}/iCloud Drive/Work", "icloud"),
    ("/Volumes/GoogleDrive/My Drive/Work", "google_drive"),
    ("C:\\Users\\Emily\\OneDrive\\Work", "onedrive"),
    ("C:\\Users\\Emily\\Dropbox\\Work", "dropbox"),
    ("C:\\Users\\Emily\\iCloudDrive\\Work", "icloud"),
    ("G:\\My Drive\\Work", "google_drive"),
    ("G:\\Мій диск\\Clients", "google_drive"),
    ("/mnt/g/My Drive/Work", "google_drive"),
    ("/mnt/g/Shared drives/Team/Work", "google_drive"),
])
def test_cloud_folder_by_path(path, provider):
    assert X.cloud_folder(path, home=MAC) == provider


@pytest.mark.parametrize("path", [
    f"{MAC}/code/acme/project", f"{MAC}/Documents/Work", f"{MAC}/Library/Application Support/Pacenote",
    "C:\\Users\\Emily\\code\\project", "/home/emily/code/x", f"{MAC}/Dropboxes/Work", f"{MAC}/OneDrivey/Work",
    f"{MAC}/code/Dropbox/Work",                       # a folder named like a provider deeper in the tree is not a mount
])
def test_local_paths_are_not_reported(path):
    assert X.cloud_folder(path, home=MAC) is None


def test_cloud_folder_home_is_inferred_from_the_path_when_not_given():
    assert X.cloud_folder("/Users/you/Dropbox/Work") == "dropbox"
    assert X.cloud_folder("C:/Users/me/OneDrive/Work") == "onedrive"
    assert X.cloud_folder("/home/emily/code") is None


def test_cloud_folder_on_disk_resolves_symlinks(tmp_path):
    real = tmp_path / "Library" / "CloudStorage" / "GoogleDrive-mike@example.com" / "My Drive" / "Work"
    real.mkdir(parents=True)
    link = tmp_path / "work-link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    assert X.cloud_folder(str(link), home=str(tmp_path)) is None           # the pure function never touches the disk
    assert X.cloud_folder_on_disk(link, home=tmp_path) == "google_drive"
