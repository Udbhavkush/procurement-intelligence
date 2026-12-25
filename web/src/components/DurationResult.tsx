import { day, number } from "@/lib/format";
import type { Prediction } from "@/lib/types";

function addDays(start: string, days: number) {
  const date = new Date(start);
  date.setUTCDate(date.getUTCDate() + days);
  return day(date.toISOString());
}

/** A scale that ends just past the longest estimate, with four or five round steps. */
function ticks(high: number) {
  const step = [10, 25, 50, 100, 200].find((size) => high / size <= 5) ?? 500;
  return Array.from({ length: Math.ceil(high / step) + 1 }, (_, i) => i * step);
}

export function DurationResult({
  prediction,
  noticeDate,
}: {
  prediction: Prediction;
  noticeDate?: string;
}) {
  if (prediction.status !== "ok") {
    return (
      <section className="note">
        <h3>
          {prediction.status === "unavailable" ? "No estimate right now" : "Not enough evidence"}
        </h3>
        <p>{prediction.reason}</p>
      </section>
    );
  }
  const { low_days: low, typical_days: typical, high_days: high } = prediction;
  const scale = ticks(high);
  const at = (days: number) => `${(days / scale[scale.length - 1]) * 100}%`;
  return (
    <>
      <p className="hero">
        About {typical} days
        <span>
          from tender notice to signed contract, likely {low} to {high}
        </span>
      </p>
      <div
        className="range"
        role="img"
        aria-label={`Likely ${low} to ${high} days, most typically ${typical}`}
      >
        <div className="range-plot">
          {scale.map((tick) => (
            <span key={tick} className="tick" style={{ left: at(tick) }}>
              {tick}
            </span>
          ))}
          <span
            className="range-bar"
            style={{ left: at(low), width: at(high - low) }}
            title={`${low} to ${high} days`}
          />
          <span className="range-dot" style={{ left: at(typical) }} title={`${typical} days`} />
        </div>
        <p className="muted">Days after the notice</p>
      </div>
      {noticeDate && (
        <p>
          With a notice on {day(noticeDate)}, expect a signature around{" "}
          <strong>{addDays(noticeDate, typical)}</strong>, and plan for as late as{" "}
          {addDays(noticeDate, high)}.
        </p>
      )}
      <div className="columns">
        <section>
          <h3>What moves this estimate</h3>
          <ul className="factors">
            {prediction.factors.map((factor) => (
              <li key={factor.name}>
                {factor.name}
                <strong>
                  {Math.abs(factor.effect_percent)}%{" "}
                  {factor.effect_percent < 0 ? "shorter" : "longer"}
                </strong>
              </li>
            ))}
          </ul>
        </section>
        <section>
          <h3>How far to trust it</h3>
          <ul>
            <li>
              The range is built to hold {prediction.range_covers_percent}% of tenders. One in five
              falls outside it.
            </li>
            <li>
              For this method and category, half of the test estimates were within{" "}
              {prediction.typical_error_days} days.
            </li>
            <li>Learned from {number(prediction.similar_tenders)} tenders of this kind.</li>
            {prediction.assumptions.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </section>
      </div>
    </>
  );
}
