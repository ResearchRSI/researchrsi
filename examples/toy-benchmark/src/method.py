"""Standardized k-nearest neighbors (the state of the art in paper/sota.md): z-score the features, then 5-NN."""
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


def fit_predict(X_train, y_train, X, seed=0):
    model = make_pipeline(StandardScaler(), KNeighborsClassifier(n_neighbors=5))
    model.fit(X_train, y_train)
    return model.predict(X)
