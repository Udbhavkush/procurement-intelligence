/** Bars inside a table: every value is printed, so it reads the same without the bars. */
export function BarTable({
  heading,
  unit,
  rows,
}: {
  heading: string;
  unit: string;
  rows: { label: string; note?: string; value: number }[];
}) {
  const most = Math.max(...rows.map((row) => row.value));
  return (
    <table className="bars">
      <thead>
        <tr>
          <th>{heading}</th>
          <th>{unit}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.label}>
            <td>
              {row.label}
              {row.note && <span className="muted">{row.note}</span>}
            </td>
            <td>
              <span className="bar-cell">
                <span className="bar" style={{ width: `${(row.value / most) * 75}%` }} />
                {Math.round(row.value).toLocaleString("en-US")}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
