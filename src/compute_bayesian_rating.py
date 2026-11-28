# Objective: choose a prior and compute a Bayesian rating

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from collections.abc import Mapping

    from src.game import Game


@dataclass(frozen=True)
class BayesianPrior:
    """Prior for the Bayesian rating: an average score associated with a reference number of votes."""

    score: float
    num_votes: float


@dataclass(frozen=True)
class ReviewObservation:
    """Review-based observation: an average score and the number of votes it is based on."""

    score: float | None
    num_votes: int | None


def choose_prior(
    observations: Mapping[str, Game | ReviewObservation],
    *,
    verbose: bool = False,
) -> BayesianPrior:
    scores = [
        observation.score
        for observation in observations.values()
        if observation.score is not None
    ]
    votes = [
        observation.num_votes
        for observation in observations.values()
        if observation.num_votes is not None
    ]

    # Data visualization to help choose a good prior
    if verbose:
        import matplotlib as mpl

        # For CI integration:
        mpl.use("Agg")

        import matplotlib.pyplot as plt

        score_max = np.max(scores)
        vote_max = np.max(votes)

        print("Highest average score:")
        print(
            [
                name
                for name, observation in observations.items()
                if observation.score is not None and observation.score >= score_max
            ],
        )

        print("Highest number of votes:")
        print(
            [
                name
                for name, observation in observations.items()
                if observation.num_votes is not None
                and observation.num_votes >= vote_max
            ],
        )

        plt.figure()
        plt.scatter(scores, votes)
        plt.xlabel("Average Score")
        plt.ylabel("Number of votes")
        plt.show()

    # TODO: Important choices below. How do you choose a good prior? Median? Average?
    return BayesianPrior(
        score=float(np.average(scores)),
        num_votes=float(np.median(votes)),
    )


def compute_bayesian_score(
    observation: Game | ReviewObservation,
    prior: BayesianPrior,
) -> float:
    return (
        prior.num_votes * prior.score + observation.num_votes * observation.score
    ) / (prior.num_votes + observation.num_votes)


def main() -> bool:
    prior = BayesianPrior(score=0.7, num_votes=pow(10, 3))

    # Loop over the number of reviews
    for num_reviews in [pow(10, n) for n in range(5)]:
        # Display the Bayesian rating of a game with as many positive and negative reviews
        observation = ReviewObservation(score=0.5, num_votes=num_reviews)

        bayesian_rating = compute_bayesian_score(observation, prior)
        print(
            f"#reviews = {num_reviews:6} \\t Bayesian rating = {bayesian_rating:.4f}",
        )

    return True


if __name__ == "__main__":
    main()
