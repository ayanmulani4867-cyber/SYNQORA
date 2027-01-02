import { memo } from "react";

function ProgressRing({ solved = 0, total = 0, breakdown = null }) {
  const pct = total > 0 ? Math.round((solved / total) * 100) : 0;
  const radius = 58;
  const stroke = 12;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference - (Math.min(100, Math.max(0, pct)) / 100) * circumference;

  const easy = breakdown?.easy || { solved: 0, total: 0 };
  const medium = breakdown?.medium || { solved: 0, total: 0 };
  const hard = breakdown?.hard || { solved: 0, total: 0 };

  const tiers = [
    { key: "easy", label: "Easy", data: easy },
    { key: "medium", label: "Medium", data: medium },
    { key: "hard", label: "Hard", data: hard },
  ];

  return (
    <div className="cz-progress-wrap">
      <div className="cz-ring-container" role="img" aria-label={`${pct}% problems solved (${solved} of ${total})`}>
        <svg width="148" height="148" viewBox="0 0 148 148">
          <defs>
            <linearGradient id="czRingGrad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#1b6dff" />
              <stop offset="100%" stopColor="#0044cc" />
            </linearGradient>
          </defs>
          <circle
            cx="74"
            cy="74"
            r={radius}
            fill="none"
            stroke="var(--cz-ring-track)"
            strokeWidth={stroke}
          />
          <circle
            cx="74"
            cy="74"
            r={radius}
            fill="none"
            stroke="url(#czRingGrad)"
            strokeWidth={stroke}
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={dashOffset}
            transform="rotate(-90 74 74)"
            style={{ transition: "stroke-dashoffset 0.35s cubic-bezier(0.22, 1, 0.36, 1)" }}
          />
        </svg>
        <div className="cz-ring-center">
          <span className="cz-ring-pct">{pct}%</span>
          <span className="cz-ring-sub">Problems Solved</span>
        </div>
      </div>

      <div className="cz-ring-legend">
        {tiers.map(({ key, label, data }) => {
          const fillPct = data.total > 0 ? Math.min(100, Math.round((data.solved / data.total) * 100)) : 0;
          return (
            <div className="cz-legend-item" key={key}>
              <div className="cz-legend-row">
                <span className="cz-legend-label">
                  <span className={`cz-dot ${key}`} aria-hidden="true" /> {label}
                </span>
                <strong>
                  {data.solved} / {data.total}
                </strong>
              </div>
              <div className="cz-legend-track" aria-hidden="true">
                <div className={`cz-legend-fill ${key}`} style={{ width: `${fillPct}%` }} />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default memo(ProgressRing);
