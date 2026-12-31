export default function ProgressRing({ solved = 0, total = 0, breakdown = null }) {
  const pct = total > 0 ? Math.round((solved / total) * 100) : 0;
  const radius = 58;
  const stroke = 13;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference - (Math.min(100, Math.max(0, pct)) / 100) * circumference;

  const easy = breakdown?.easy || { solved: 0, total: 0 };
  const medium = breakdown?.medium || { solved: 0, total: 0 };
  const hard = breakdown?.hard || { solved: 0, total: 0 };

  return (
    <div className="cz-progress-wrap">
      <div className="cz-ring-container" role="img" aria-label={`${pct}% problems solved (${solved} of ${total})`}>
        <svg width="148" height="148" viewBox="0 0 148 148">
          <circle
            cx="74"
            cy="74"
            r={radius}
            fill="none"
            stroke="#e2e8f0"
            strokeWidth={stroke}
          />
          <circle
            cx="74"
            cy="74"
            r={radius}
            fill="none"
            stroke="#0055ff"
            strokeWidth={stroke}
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={dashOffset}
            transform="rotate(-90 74 74)"
            style={{ transition: "stroke-dashoffset 0.5s ease" }}
          />
        </svg>
        <div className="cz-ring-center">
          <span className="cz-ring-pct">{pct}%</span>
          <span className="cz-ring-sub">Problems Solved</span>
        </div>
      </div>

      <div className="cz-ring-legend">
        <div className="cz-legend-row">
          <span className="cz-legend-label">
            <span className="cz-dot easy" aria-hidden="true" /> Easy
          </span>
          <strong>
            {easy.solved} / {easy.total}
          </strong>
        </div>
        <div className="cz-legend-row">
          <span className="cz-legend-label">
            <span className="cz-dot medium" aria-hidden="true" /> Medium
          </span>
          <strong>
            {medium.solved} / {medium.total}
          </strong>
        </div>
        <div className="cz-legend-row">
          <span className="cz-legend-label">
            <span className="cz-dot hard" aria-hidden="true" /> Hard
          </span>
          <strong>
            {hard.solved} / {hard.total}
          </strong>
        </div>
      </div>
    </div>
  );
}
