import os
import tempfile
import unittest
from copy import deepcopy
from math import isfinite
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import compute_regional_stats
import compute_stats
import create_dict_using_json
from src import appids, compute_bayesian_rating, compute_wilson_score
from src.game import Game

DICT_FILENAME = Path("dict_top_rated_games_on_steam.json")
ID_LIST_FILENAME = Path("idlist.txt")


def make_game(
    name,
    num_pos,
    num_neg,
    *,
    appid=None,
    num_owners=0.0,
    wilson_score=0.5,
    bayesian_rating=0.5,
    should_appear_in_ranking=True,
):
    return Game(
        appid=appid or name,
        name=name,
        wilson_score=wilson_score,
        bayesian_rating=bayesian_rating,
        num_owners=num_owners,
        num_players=None,
        median_playtime=0,
        average_playtime=0,
        num_positive_reviews=num_pos,
        num_negative_reviews=num_neg,
        should_appear_in_ranking=should_appear_in_ranking,
    )


def make_steamspy_game(name, positive, negative, owners):
    return {
        "name": name,
        "positive": positive,
        "negative": negative,
        "owners": owners,
        "players_forever": positive + negative,
        "median_forever": 60,
        "average_forever": 120,
    }


def make_steamspy_data():
    data = {
        "1": make_steamspy_game("Blockbuster", 850, 150, "1000000"),
        "2": make_steamspy_game("Average game", 75, 25, "10000..20000"),
        "3": make_steamspy_game("Hidden gem", 19, 1, "1000..2000"),
    }
    for index, appid in enumerate(sorted(appids.appid_hidden_gems_reference_set)):
        data[appid] = make_steamspy_game(
            f"Reference {appid}",
            90 + index,
            10 + index,
            str(10000 + index * 1000),
        )
    return data


def make_game_features(steamspy_data):
    features = {}
    for appid, game in steamspy_data.items():
        num_pos = game["positive"]
        num_neg = game["negative"]
        french_pos = max(num_pos // 2, 1)
        french_neg = max(num_neg // 2, 1)
        features[appid] = {
            "en": {
                "voted": num_pos + num_neg,
                "voted_up": num_pos,
                "voted_down": num_neg,
            },
            "fr": {
                "voted": french_pos + french_neg,
                "voted_up": french_pos,
                "voted_down": french_neg,
            },
        }
    return features


class IsolatedWorkflowTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.previous_cwd = Path.cwd()
        os.chdir(self.temp_dir.name)
        self.addCleanup(os.chdir, self.previous_cwd)

        self.steamspy_data = make_steamspy_data()
        self.game_feature_dict = make_game_features(self.steamspy_data)
        self.all_languages = ["en", "fr"]
        self.keyword_app_ids = {
            "Early Access": {"1", "2"},
            "Free To Play": {"3"},
            "Action": set(self.steamspy_data),
            "Indie": {"1", "2", "3"},
            "RPG": set(self.steamspy_data),
            "Visual Novel": {"1"},
            "Anime": {"2"},
        }

        self.start_patch(
            "steamspypi.load",
            side_effect=lambda: deepcopy(self.steamspy_data),
        )
        self.start_patch(
            "src.download_json.get_appid_by_keyword",
            side_effect=self.get_keyword_app_ids,
        )
        compute_regional_stats.save_to_json(
            self.game_feature_dict,
            compute_regional_stats.get_language_features_filename(),
        )
        compute_regional_stats.save_to_json(
            self.all_languages,
            compute_regional_stats.get_all_languages_filename(),
        )

    def start_patch(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def get_keyword_app_ids(self, keyword):
        return set(self.keyword_app_ids.get(keyword, set()))

    def create_games_dictionary(self):
        self.assertTrue(create_dict_using_json.main())
        return compute_stats.load_games_from_json(DICT_FILENAME)

    def run_current_global_workflow(self, **overrides):
        options = {
            "quality_measure_str": "wilson_score",
            "popularity_measure_str": "num_reviews",
            "perform_optimization_at_runtime": False,
            "num_top_games_to_print": 50,
            "verbose": False,
        }
        options.update(overrides)
        self.assertTrue(compute_stats.run_workflow(**options))
        return ID_LIST_FILENAME.read_text(encoding="utf-8").splitlines()

    def run_global_workflow(self, **overrides):
        self.create_games_dictionary()
        return self.run_current_global_workflow(**overrides)

    def run_regional_workflow(self, **overrides):
        options = {
            "quality_measure_str": "wilson_score",
            "popularity_measure_str": "num_reviews",
            "perform_optimization_at_runtime": True,
            "num_top_games_to_print": 50,
            "verbose": False,
            "load_from_cache": True,
            "compute_prior_on_whole_steam_catalog": False,
            "compute_language_specific_prior": False,
        }
        options.update(overrides)
        self.assertTrue(compute_regional_stats.run_regional_workflow(**options))
        return {
            language: compute_regional_stats.get_regional_ranking_filename(
                language,
            ).read_text(encoding="utf-8")
            for language in self.all_languages
        }


class TestAppidsMethods(unittest.TestCase):
    def test_main(self):
        self.assertTrue(appids.main())


class TestComputeWilsonScoreMethods(unittest.TestCase):
    def test_compute_wilson_score(self):
        wilson_score_value = compute_wilson_score.compute_wilson_score(
            num_pos=90,
            num_neg=10,
            confidence=0.975,
        )
        self.assertGreater(wilson_score_value, 0)

    def test_main(self):
        self.assertTrue(compute_wilson_score.main())


class TestComputeBayesianRatingMethods(unittest.TestCase):
    def test_choose_prior(self):
        observations = {
            "Blockbuster": make_game("Blockbuster", 850, 150),
            "Average game": make_game("Average game", 75, 25),
            "Hidden gem": make_game("Hidden gem", 19, 1),
        }
        bayes_prior = compute_bayesian_rating.choose_prior(observations)
        self.assertEqual(
            bayes_prior,
            compute_bayesian_rating.BayesianPrior(score=0.85, num_votes=100),
        )

    def test_main(self):
        self.assertTrue(compute_bayesian_rating.main())


class TestRankingFilters(unittest.TestCase):
    def setUp(self):
        self.games = {
            "1": make_game("One", 9, 1, appid="1"),
            "2": make_game("Two", 8, 2, appid="2"),
        }

    def rank(self, **kwargs):
        return compute_stats.rank_games(
            self.games,
            alpha=1.0,
            appid_reference_set=set(),
            verbose=True,
            **kwargs,
        )[1]

    def test_empty_include_filter_returns_no_games(self):
        self.assertEqual(self.rank(filtered_app_ids_to_show=set()), [])

    def test_none_include_filter_returns_all_games(self):
        ranking = self.rank(filtered_app_ids_to_show=None)
        self.assertEqual({row[2] for row in ranking}, {"1", "2"})

    def test_empty_exclude_filter_returns_all_games(self):
        ranking = self.rank(filtered_app_ids_to_hide=set())
        self.assertEqual({row[2] for row in ranking}, {"1", "2"})

    def test_exclude_filter_removes_matching_games(self):
        ranking = self.rank(filtered_app_ids_to_hide={"1"})
        self.assertEqual({row[2] for row in ranking}, {"2"})


class TestOptimizeAlpha(unittest.TestCase):
    def setUp(self):
        self.games = {
            "ref": make_game(
                "Reference",
                90,
                10,
                appid="ref",
                num_owners=100,
                wilson_score=0.9,
                bayesian_rating=0.9,
            ),
            "popular": make_game(
                "Popular",
                900,
                100,
                appid="popular",
                num_owners=10000,
                wilson_score=0.8,
                bayesian_rating=0.8,
            ),
            "hidden": make_game(
                "Hidden",
                19,
                1,
                appid="hidden",
                num_owners=10,
                wilson_score=0.95,
                bayesian_rating=0.95,
            ),
        }

    def optimize(self, **overrides):
        options = {
            "appid_reference_set": {"ref"},
            "popularity_measure_str": "num_owners",
            "quality_measure_str": "wilson_score",
            "verbose": False,
        }
        options.update(overrides)
        return compute_stats.optimize_for_alpha(self.games, **options)

    def test_alpha_is_positive_and_finite(self):
        for popularity_measure in ("num_owners", "num_reviews"):
            with self.subTest(popularity_measure=popularity_measure):
                alpha = self.optimize(
                    popularity_measure_str=popularity_measure,
                )[0]
                self.assertTrue(isfinite(alpha))
                self.assertGreater(alpha, 0)

    def test_zero_popularity_has_positive_alpha(self):
        for game in self.games.values():
            game.num_owners = 0
        self.assertGreater(self.optimize()[0], 0)

    def test_empty_games_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "At least one game"):
            compute_stats.optimize_for_alpha({}, verbose=False)

    def test_missing_reference_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "reference game"):
            self.optimize(appid_reference_set={"missing"})

    def test_invalid_popularity_is_rejected(self):
        for invalid_value in (-1, float("nan"), float("inf")):
            with self.subTest(invalid_value=invalid_value):
                self.games["ref"].num_owners = invalid_value
                with self.assertRaisesRegex(ValueError, "finite and non-negative"):
                    self.optimize()

    def test_optimizer_uses_bounded_log_search(self):
        def fake_minimize(*, fun, x0, method, bounds):
            self.assertEqual(method, "Nelder-Mead")
            ((lower, upper),) = bounds
            self.assertLess(lower, upper)
            self.assertLessEqual(lower, x0[0])
            self.assertLessEqual(x0[0], upper)
            self.assertTrue(isfinite(fun([lower])))
            self.assertTrue(isfinite(fun([upper])))
            return SimpleNamespace(success=True, x=x0, message="")

        with patch("compute_stats.minimize", side_effect=fake_minimize):
            self.assertGreater(self.optimize()[0], 0)

    def test_optimizer_failure_is_reported(self):
        result = SimpleNamespace(
            success=False,
            x=[0.0],
            message="iteration limit",
        )
        with (
            patch("compute_stats.minimize", return_value=result),
            self.assertRaisesRegex(RuntimeError, "iteration limit"),
        ):
            self.optimize()


class TestCreateDictUsingJsonMethods(IsolatedWorkflowTestCase):
    def test_main(self):
        games = self.create_games_dictionary()
        self.assertEqual(set(games), set(self.steamspy_data))
        self.assertTrue(DICT_FILENAME.is_file())
        for game in games.values():
            self.assertIsNotNone(game.bayesian_rating)


class TestComputeRegionalStatsMethods(IsolatedWorkflowTestCase):
    def test_workflow_combinations(self):
        cases = [
            ("wilson_score", "num_reviews", False, False),
            ("wilson_score", "num_owners", False, False),
            ("bayesian_rating", "num_reviews", False, True),
            ("bayesian_rating", "num_owners", False, True),
            ("bayesian_rating", "num_reviews", False, False),
            ("bayesian_rating", "num_owners", False, False),
            ("bayesian_rating", "num_reviews", True, False),
            ("bayesian_rating", "num_owners", True, False),
        ]
        for quality, popularity, global_prior, language_prior in cases:
            with self.subTest(
                quality=quality,
                popularity=popularity,
                global_prior=global_prior,
                language_prior=language_prior,
            ):
                rankings = self.run_regional_workflow(
                    quality_measure_str=quality,
                    popularity_measure_str=popularity,
                    compute_prior_on_whole_steam_catalog=global_prior,
                    compute_language_specific_prior=language_prior,
                )
                self.assertEqual(set(rankings), set(self.all_languages))
                for ranking in rankings.values():
                    self.assertTrue(ranking)


class TestComputeStatsMethods(IsolatedWorkflowTestCase):
    def test_workflow_combinations(self):
        for quality in ("wilson_score", "bayesian_rating"):
            for popularity in ("num_reviews", "num_owners"):
                with self.subTest(quality=quality, popularity=popularity):
                    ranking = self.run_global_workflow(
                        quality_measure_str=quality,
                        popularity_measure_str=popularity,
                    )
                    self.assertTrue(ranking)

    def test_filtering_in(self):
        ranking = self.run_global_workflow(
            keywords_to_include=["Early Access", "Action"],
        )
        self.assertEqual(set(ranking), {"1", "2"})

    def test_filtering_in_unknown_tag(self):
        ranking = self.run_global_workflow(keywords_to_include=["Rogue-Like"])
        self.assertEqual(ranking, [])

    def test_filtering_in_disjoint_tags(self):
        ranking = self.run_global_workflow(
            keywords_to_include=["Early Access", "Free To Play"],
        )
        self.assertEqual(ranking, [])

    def test_filtering_out(self):
        ranking = self.run_global_workflow(
            keywords_to_exclude=["Visual Novel", "Anime"],
        )
        self.assertTrue(ranking)
        self.assertTrue(set(ranking).isdisjoint({"1", "2"}))

    def test_removing_reference_hidden_gems(self):
        games = self.create_games_dictionary()
        for appid in appids.appid_hidden_gems_reference_set:
            games[appid].should_appear_in_ranking = False
        compute_stats.save_games_to_json(games, DICT_FILENAME)

        ranking = self.run_current_global_workflow(
            keywords_to_include=["Action", "Indie", "RPG"],
        )
        self.assertEqual(set(ranking), {"1", "2", "3"})
        self.assertTrue(set(ranking).isdisjoint(appids.appid_hidden_gems_reference_set))

    def test_optimized_workflow(self):
        ranking = self.run_global_workflow(
            popularity_measure_str="num_owners",
            perform_optimization_at_runtime=True,
        )
        self.assertTrue(ranking)

    def test_main(self):
        self.create_games_dictionary()
        self.assertTrue(compute_stats.main())
        self.assertTrue(ID_LIST_FILENAME.is_file())


if __name__ == "__main__":
    unittest.main()
