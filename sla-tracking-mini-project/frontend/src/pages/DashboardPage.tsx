import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getSlaDashboard, type SlaDashboard } from "../api/client";
import "./DashboardPage.css";

function DashboardPage() {
  const [dashboard, setDashboard] = useState<SlaDashboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;

    getSlaDashboard()
      .then((data) => {
        if (active) {
          setDashboard(data);
        }
      })
      .catch((requestError) => {
        if (active) {
          setError(
            requestError instanceof Error
              ? requestError.message
              : "Failed to load the SLA dashboard."
          );
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  const isEmpty =
    dashboard !== null &&
    dashboard.open_count === 0 &&
    dashboard.overdue_count === 0 &&
    dashboard.due_soon_count === 0;

  return (
    <div className="dashboard-page">
      <header className="dashboard-page__header">
        <h1>SLA Dashboard</h1>
        <Link to="/">Back to tickets</Link>
      </header>

      {loading && <p>Loading dashboard...</p>}
      {error && <p role="alert">{error}</p>}

      {!loading && !error && dashboard && (
        <>
          {isEmpty && (
            <p className="dashboard-page__empty">
              No tickets to summarise yet.
            </p>
          )}

          <section
            className="dashboard-page__cards"
            aria-label="SLA summary"
          >
            <article className="dashboard-card">
              <h2>Open</h2>
              <p
                className="dashboard-card__value"
                data-testid="dashboard-open-count"
              >
                {dashboard.open_count}
              </p>
            </article>
            <article className="dashboard-card">
              <h2>Overdue</h2>
              <p
                className="dashboard-card__value"
                data-testid="dashboard-overdue-count"
              >
                {dashboard.overdue_count}
              </p>
            </article>
            <article className="dashboard-card">
              <h2>Due soon</h2>
              <p
                className="dashboard-card__value"
                data-testid="dashboard-due-soon-count"
              >
                {dashboard.due_soon_count}
              </p>
            </article>
          </section>

          <section
            className="dashboard-page__priorities"
            aria-label="Open tickets by priority"
          >
            <h2>Open tickets by priority</h2>
            <dl className="dashboard-priorities">
              <div className="dashboard-priorities__item">
                <dt>Low</dt>
                <dd data-testid="dashboard-low-count">
                  {dashboard.open_by_priority.low}
                </dd>
              </div>
              <div className="dashboard-priorities__item">
                <dt>Medium</dt>
                <dd data-testid="dashboard-medium-count">
                  {dashboard.open_by_priority.medium}
                </dd>
              </div>
              <div className="dashboard-priorities__item">
                <dt>High</dt>
                <dd data-testid="dashboard-high-count">
                  {dashboard.open_by_priority.high}
                </dd>
              </div>
            </dl>
          </section>
        </>
      )}
    </div>
  );
}

export default DashboardPage;
