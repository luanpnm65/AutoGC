"""Custom cast mode: slot selection, per-battle limits, and plan parsing."""

from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys
import unittest

from PIL import Image

import autoplay
from autoplay import (
    Player,
    Screen,
    format_cast_plan,
    parse_cast_plan,
)
from emulator import EmulatorTarget


class CastPlanParsingTests(unittest.TestCase):
    def test_canonical_tokens_and_limits(self):
        self.assertEqual(parse_cast_plan("archer1=3,skill1=2,skill9=inf"),
                         {0: 3, 2: 2, 10: None})

    def test_hero_slot_aliases_case_and_spaces(self):
        self.assertEqual(parse_cast_plan(" ARCHER2 = 1 , Hero4=2,hero12=1"),
                         {1: 1, 2: 2, 10: 1})

    def test_bare_token_and_star_mean_unlimited(self):
        self.assertEqual(parse_cast_plan("archer1,skill3=*"), {0: None, 4: None})

    def test_zero_disables_the_slot(self):
        self.assertEqual(parse_cast_plan("skill1=0,skill2=1"), {3: 1})
        self.assertEqual(parse_cast_plan(""), {})
        self.assertEqual(parse_cast_plan(None), {})

    def test_format_round_trips(self):
        plan = parse_cast_plan("hero12=inf,archer1=3,skill1=2")
        self.assertEqual(format_cast_plan(plan), "archer1=3,skill1=2,skill9=inf")
        self.assertEqual(parse_cast_plan(format_cast_plan(plan)), plan)

    def test_invalid_plans_raise(self):
        for spec in ("foo=1", "smith=1", "hero3=1", "skill1=1,hero4=2",
                     "skill1=-1", "skill1=abc", "skill10=1", "archer3=1"):
            with self.subTest(spec=spec):
                with self.assertRaises(ValueError):
                    parse_cast_plan(spec)

    def test_mapping_plan_validation(self):
        self.assertEqual(parse_cast_plan({2: 1, 10: None}), {2: 1, 10: None})
        self.assertEqual(parse_cast_plan({2: 0}), {})
        for plan in ({11: 1}, {-1: 1}, {"skill1": 1}, {2: -1}, {2: "3"}, {2: True}):
            with self.subTest(plan=plan):
                with self.assertRaises(ValueError):
                    parse_cast_plan(plan)


class CustomCastPlayerTests(unittest.TestCase):
    def make_player(self, plan, mode="custom"):
        return Player("wave", lambda *args: None, watch_ads=False,
                      cast_mode=mode, cast_plan=plan)

    def test_only_selected_slots_cast_in_priority_order(self):
        player = self.make_player("archer2=1,skill1=1")
        # Archer 1 is not selected, so Archer 2 fires first, then skill 1.
        self.assertEqual(player.cast(0, (0, 1, 2)).name, "cast archer skill 2")
        self.assertEqual(player.cast(0.2, (0, 1, 2)).name, "cast skill 1")
        # Both limits are now reached; Archer 1 stays unselected forever.
        self.assertIsNone(player.cast(0.4, (0, 1, 2)))

    def test_per_battle_limit_survives_latch_cycle(self):
        player = self.make_player("skill1=1")
        self.assertEqual(player.cast(0, (2,)).name, "cast skill 1")
        self.assertIsNone(player.cast(0.2, ()))
        self.assertIsNone(player.cast(0.4, ()))
        # The latch has released and the bar is full again, but the slot
        # already cast its single allowed cast in this battle.
        self.assertIsNone(player.cast(0.6, (2,)))
        self.assertNotIn(2, player.skills_used)

    def test_unlimited_slot_casts_repeatedly(self):
        player = self.make_player("skill1=inf")
        self.assertEqual(player.cast(0, (2,)).name, "cast skill 1")
        self.assertIsNone(player.cast(0.2, ()))
        self.assertIsNone(player.cast(0.4, ()))
        self.assertEqual(player.cast(0.6, (2,)).name, "cast skill 1")

    def test_selected_slot12_casts_without_boss_in_custom_mode(self):
        player = self.make_player("skill9=1")
        self.assertEqual(player.cast(0, (10,), boss=False).name, "cast skill 9")
        # In auto mode the same slot is still held until a Boss appears.
        auto = Player("wave", lambda *args: None, watch_ads=False)
        self.assertIsNone(auto.cast(0, (10,), boss=False))
        self.assertEqual(auto.cast(0.2, (10,), boss=True).name, "cast skill 9")

    def test_selected_slot4_casts_early_and_uses_its_battle_limit(self):
        player = self.make_player("archer1=1,skill1=1")
        battle = Screen("battle", ready=(0, 2), smith_ready=True, hp_low=True)
        self.assertIsNone(player.feed(0, battle))
        self.assertIsNone(player.feed(0.24, battle))
        self.assertEqual(player.feed(0.25, battle).name, "cast skill 1")
        self.assertEqual(player.cast_counts, {2: 1})
        self.assertEqual(player.feed(0.45, battle).name, "cast Smith (HP < 50%)")
        self.assertEqual(player.feed(0.66, battle).name, "cast archer skill 1")
        # Releasing the latch does not replenish this battle's cast limit.
        self.assertIsNone(player.feed(0.9, Screen("battle", ready=())))
        self.assertIsNone(player.feed(1.1, Screen("battle", ready=())))
        self.assertIsNone(player.feed(1.3, Screen("battle", ready=(2,))))

    def test_unselected_slot4_never_casts_even_during_early_window(self):
        player = self.make_player("archer1=1,skill2=1")
        battle = Screen("battle", ready=(0, 2, 3))
        self.assertIsNone(player.feed(0, battle))
        self.assertIsNone(player.feed(0.25, battle))
        self.assertNotIn(2, player.skills_used)
        self.assertEqual(player.feed(0.45, battle).name, "cast archer skill 1")
        self.assertEqual(player.feed(0.66, battle).name, "cast skill 2")
        self.assertEqual(player.cast_counts, {0: 1, 3: 1})

    def test_smith_emergency_cast_is_unchanged_by_custom_mode(self):
        player = self.make_player("skill1=1")
        action = player.cast(0, (), smith_ready=True, hp_low=True)
        self.assertEqual(action.name, "cast Smith (HP < 50%)")
        self.assertNotIn("smith", player.cast_counts)

    def test_cancel_cast_rolls_back_the_count(self):
        player = self.make_player("skill1=1")
        self.assertEqual(player.cast(0, (2,)).name, "cast skill 1")
        player.cancel_cast(2)
        self.assertEqual(player.cast_counts, {})
        self.assertEqual(player.cast(0.2, (2,)).name, "cast skill 1")

    def test_counts_reset_for_the_next_battle_only(self):
        player = self.make_player("skill1=1")
        battle = Screen("battle", ready=(2,))
        self.assertIsNone(player.feed(0, battle))
        self.assertEqual(player.feed(0.5, battle).name, "cast skill 1")
        player.feed(0.7, Screen("battle", ready=()))
        player.feed(0.9, Screen("battle", ready=()))
        self.assertIsNone(player.feed(1.1, battle))  # limit reached this battle
        player.feed(1.3, Screen("victory"))
        player.feed(1.5, Screen("home"))
        player.feed(3.0, Screen("home"))
        self.assertIsNone(player.feed(3.5, battle))
        self.assertEqual(player.feed(4.0, battle).name, "cast skill 1")

    def test_captcha_interruption_does_not_reset_counts(self):
        player = self.make_player("skill1=1")
        battle = Screen("battle", ready=(2,))
        self.assertIsNone(player.feed(0, battle))
        self.assertEqual(player.feed(0.5, battle).name, "cast skill 1")
        player.feed(0.7, Screen("captcha"))
        self.assertIsNone(player.feed(1.0, Screen("battle", ready=())))
        self.assertIsNone(player.feed(1.5, Screen("battle", ready=())))
        # Same battle after the CAPTCHA: the single allowed cast is spent.
        self.assertIsNone(player.feed(1.7, battle))

    def test_invalid_player_configuration_raises(self):
        with self.assertRaises(ValueError):
            Player("wave", lambda *args: None, cast_mode="manual")
        with self.assertRaises(ValueError):
            Player("wave", lambda *args: None, cast_mode="auto", cast_plan="skill1=1")
        with self.assertRaises(ValueError):
            Player("wave", lambda *args: None, cast_mode="custom", cast_plan="foo=1")
        with self.assertRaises(ValueError):
            Player("wave", lambda *args: None, cast_mode="custom", cast_plan="skill1=0")


class CustomCastPlayTests(unittest.TestCase):
    def args(self, **overrides):
        values = dict(mode="wave", skip=None, tap=False, humanize=True,
                      upgrade_hero=None, upgrade_tower=None, upgrade_gems=None,
                      upgrade_levels=None, auto_captcha=False, ads=False,
                      video=Path("recording.mp4"), serial="device", seconds=5,
                      cast_mode="custom", cast_plan="skill2=1")
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_preview_casts_only_the_selected_slot(self):
        frame = Image.new("RGB", (640, 360))
        with patch.object(autoplay, "replay_frames",
                          return_value=iter([(0, frame), (0.5, frame), (1, frame)])), \
                patch.object(autoplay, "Vision") as vision, \
                patch.object(autoplay, "adb_run") as adb, \
                patch("builtins.print") as output:
            vision.return_value.classify.return_value = Screen("battle", ready=(2, 3))
            autoplay.play(self.args(), None, lambda *args: None, None)
            # skill1 (index 2) is not in the plan; only skill2 (index 3) casts.
            output.assert_any_call("PREVIEW cast skill 2 (373, 184)", flush=True)
            output.assert_any_call(
                "PREVIEW mode=wave cast=custom(skill2=1) source=recording.mp4", flush=True)
            adb.assert_not_called()

    def test_live_foreground_cancellation_does_not_use_up_the_limit(self):
        frame = Image.new("RGB", (1280, 720))
        game = ("com.raongames.growcastle", "game")
        target = EmulatorTarget(emulator="ldplayer", adb=Path("adb"), serial="device",
                                instance="test", display_name="test")
        with patch.object(autoplay, "ensure_adb_connected", return_value="device"), \
                patch.object(autoplay, "adb_frames", return_value=iter([(0, frame), (.5, frame),
                                                                          (1, frame), (1.5, frame)])), \
                patch.object(autoplay, "foreground_window", side_effect=[
                    game, game, ("other.app", "activity"), game, game, game]), \
                patch.object(autoplay, "Vision") as vision, \
                patch.object(autoplay, "adb_run") as adb, \
                patch("builtins.print"):
            vision.return_value.classify.return_value = Screen("battle", ready=(2,))
            autoplay.play(self.args(tap=True, video=None, cast_plan="skill1=1"),
                          target, lambda *args: None, None)
            adb.assert_called_once_with(Path("adb"), "device", "shell", "input", "tap",
                                        "293", "184")

    def test_cli_requires_a_plan_for_custom_mode(self):
        for argv in (
            ["autoplay.py", "--cast-mode", "custom"],
            ["autoplay.py", "--cast-mode", "auto", "--cast-plan", "skill1=1"],
            ["autoplay.py", "--cast-mode", "custom", "--cast-plan", "skill1=0"],
            ["autoplay.py", "--cast-mode", "custom", "--cast-plan", "bogus=1"],
        ):
            with self.subTest(argv=argv):
                with patch.object(sys, "argv", argv), redirect_stderr(StringIO()):
                    with self.assertRaises(SystemExit):
                        autoplay.main()


if __name__ == "__main__":
    unittest.main()
