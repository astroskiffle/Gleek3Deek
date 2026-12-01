"""The memory check's arithmetic (the measuring itself needs the real viewer and is run by hand)."""
import memcheck


def test_flat_memory_is_steady():
    s = [500, 520, 530, 531, 530, 531, 530, 531, 530, 531]
    assert abs(memcheck.growth_per_round(s)) < 0.5
    assert memcheck.verdict(memcheck.growth_per_round(s), 3.0) == "STEADY"


def test_steady_climb_is_found():
    s = [500 + 10 * i for i in range(12)]
    g = memcheck.growth_per_round(s)
    assert 9.9 < g < 10.1 and memcheck.verdict(g, 3.0) == "GROWING"


def test_warmup_is_ignored():
    s = [100, 300, 500] + [500] * 9          # big jump while warming up, then flat
    assert abs(memcheck.growth_per_round(s)) < 0.01


def test_too_few_samples_give_zero():
    assert memcheck.growth_per_round([1, 2, 3, 4]) == 0.0


def test_one_noisy_sample_does_not_decide():
    s = [500] * 6 + [560] + [500] * 5
    assert memcheck.verdict(memcheck.growth_per_round(s), 3.0) == "STEADY"


def test_rss_is_a_positive_number_here():
    assert memcheck.rss_mb() > 0


def test_parser_defaults():
    a = memcheck.build_parser().parse_args([])
    assert a.cycles == 0 and a.max_models == 12 and a.limit == 3.0 and a.paths == []


def test_a_short_spike_is_not_growth():
    s = [500] * 5 + [640, 630] + [500] * 8        # a spike of two rounds, then back to normal
    assert memcheck.verdict(memcheck.growth_per_round(s), 3.0) == "STEADY"


def test_a_slow_real_climb_is_still_found_through_noise():
    s = [500 + 6 * i + (40 if i % 3 == 0 else -20) for i in range(16)]
    assert memcheck.verdict(memcheck.growth_per_round(s), 3.0) == "GROWING"
