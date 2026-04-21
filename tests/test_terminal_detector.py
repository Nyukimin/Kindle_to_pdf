from kindle_capture.capture import TerminalDetector


class TestLocationBased:
    def test_first_observation_never_terminal(self):
        d = TerminalDetector(repeat=2)
        assert d.observe("loc1", "h1") is False

    def test_two_distinct_locations_not_terminal(self):
        d = TerminalDetector(repeat=2)
        d.observe("loc1", "h1")
        assert d.observe("loc2", "h2") is False

    def test_repeat_2_requires_3_consecutive_same_locations(self):
        """repeat=2 means: terminal when locations match `repeat` times AFTER first."""
        d = TerminalDetector(repeat=2)
        assert d.observe("loc_end", "h1") is False
        assert d.observe("loc_end", "h2") is False
        assert d.observe("loc_end", "h3") is True

    def test_higher_repeat_threshold(self):
        d = TerminalDetector(repeat=3)
        for _ in range(3):
            assert d.observe("loc_end", "diff_hash_each_call") is False
        # but only with same hash too — let's vary phash to isolate location signal
        # 4th observation with same loc → terminal
        assert d.observe("loc_end", "another") is True


class TestPhashFallback:
    def test_no_location_uses_phash(self):
        d = TerminalDetector(repeat=2)
        assert d.observe(None, "h_end") is False
        assert d.observe(None, "h_end") is False
        assert d.observe(None, "h_end") is True

    def test_phash_changes_resets(self):
        d = TerminalDetector(repeat=2)
        d.observe(None, "h_end")
        d.observe(None, "h_end")
        assert d.observe(None, "different") is False


class TestMixedSignals:
    def test_phash_terminal_even_when_location_varies(self):
        d = TerminalDetector(repeat=2)
        d.observe("loc1", "h_same")
        d.observe("loc2", "h_same")
        # 3rd: location varies but phash repeated 3 times → terminal via phash
        assert d.observe("loc3", "h_same") is True

    def test_location_terminal_takes_priority(self):
        d = TerminalDetector(repeat=2)
        d.observe("loc_end", "h1")
        d.observe("loc_end", "h2")
        # 3rd: location stays same → terminal regardless of phash diversity
        assert d.observe("loc_end", "h3") is True
