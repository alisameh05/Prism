"""Synchronous training adapters for the isolated baseline workers."""

from .baseline_jobs import Baseline, FitInput
from .trainers.train_ann import ANNSettings, fit as train_ann
from .trainers.train_lr import LogisticRegressionSettings, fit
from .trainers.train_tree import DecisionTreeSettings, fit as fit_tree


def fit_logistic_regression(inputs: FitInput, baseline: Baseline) -> None:
    """Run one unweighted fit on the worker's training rows."""
    if baseline.model_id != "logistic_regression" or baseline.imbalance_treatment != "unweighted":
        raise ValueError("Expected the unweighted Logistic Regression baseline.")
    settings = baseline.settings
    if settings.keys() != {"optimizer", "epochs", "learning_rate", "l2"} or settings["optimizer"] != "gradient_descent":
        raise ValueError("Expected Logistic Regression gradient descent settings.")
    epochs = settings["epochs"]
    learning_rate = settings["learning_rate"]
    l2 = settings["l2"]
    if type(epochs) is not int or not isinstance(learning_rate, (int, float)) or not isinstance(l2, (int, float)):
        raise ValueError("Invalid Logistic Regression baseline settings.")
    fit(
        inputs.features,
        inputs.label_indices,
        inputs.class_order,
        LogisticRegressionSettings(epochs=epochs, learning_rate=learning_rate, l2=l2, seed=baseline.seed),
    )


def fit_decision_tree(inputs: FitInput, baseline: Baseline) -> None:
    """Run one unweighted entropy tree fit on the worker's training rows."""
    if baseline.model_id != "decision_tree" or baseline.imbalance_treatment != "unweighted":
        raise ValueError("Expected the unweighted Decision Tree baseline.")
    settings = baseline.settings
    if settings.keys() != {"criterion", "max_depth", "min_samples_split", "min_samples_leaf"} or settings["criterion"] != "entropy":
        raise ValueError("Expected Decision Tree entropy settings.")
    max_depth = settings["max_depth"]
    min_samples_split = settings["min_samples_split"]
    min_samples_leaf = settings["min_samples_leaf"]
    if type(max_depth) is not int or type(min_samples_split) is not int or type(min_samples_leaf) is not int:
        raise ValueError("Decision Tree split and depth settings must be integers.")
    fit_tree(
        inputs.features,
        inputs.label_indices,
        inputs.class_order,
        DecisionTreeSettings(
            max_depth=max_depth, min_samples_split=min_samples_split, min_samples_leaf=min_samples_leaf,
            seed=baseline.seed,
        ),
    )


def fit_ann(inputs: FitInput, baseline: Baseline) -> None:
    """Run one unweighted ReLU ANN fit on the worker's training rows."""
    if baseline.model_id != "ann" or baseline.imbalance_treatment != "unweighted":
        raise ValueError("Expected the unweighted ANN baseline.")
    settings = baseline.settings
    required = {"hidden_units", "hidden_activation", "optimizer", "epochs", "batch_size", "learning_rate", "l2"}
    if settings.keys() != required or settings["hidden_activation"] != "relu":
        raise ValueError("Expected ANN settings with a ReLU hidden layer.")
    optimizer = settings["optimizer"]
    hidden_width = settings["hidden_units"]
    epochs = settings["epochs"]
    batch_size = settings["batch_size"]
    learning_rate = settings["learning_rate"]
    l2 = settings["l2"]
    if (
        type(hidden_width) is not int or type(epochs) is not int or type(batch_size) is not int
        or not isinstance(learning_rate, (int, float)) or not isinstance(l2, (int, float))
        or not isinstance(optimizer, str)
    ):
        raise ValueError("Invalid ANN baseline settings.")
    train_ann(
        inputs.features,
        inputs.label_indices,
        inputs.class_order,
        ANNSettings(
            hidden_width=hidden_width, epochs=epochs, batch_size=batch_size, learning_rate=learning_rate,
            l2=l2, seed=baseline.seed, optimizer=optimizer,
        ),
    )
