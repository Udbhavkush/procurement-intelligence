export const COUNTRY_NAMES: Record<string, string> = {
  ET: "Ethiopia",
  KE: "Kenya",
  RW: "Rwanda",
  TZ: "Tanzania",
  UG: "Uganda",
};

const REPORT_TYPES: Record<string, string> = {
  ICRR: "Independent review",
  PPAR: "Independent evaluation",
  ICR: "Completion report",
  ISR: "Progress report",
  PAD: "Appraisal document",
  PLAN: "Procurement plan",
};

export const reportType = (type: string) => REPORT_TYPES[type] ?? type;

/** Report titles arrive as "Disclosable Version of the ISR - Name - P123456 - Sequence No : 09". */
export function reportTitle(title: string) {
  const isr =
    title.match(/^Disclosable Version of the ISR - (.+) - P\d+ - Sequence No ?: ?0*(\d+)/) ??
    title.match(/^(.+?) ?: P\d+ - Implementation Status Results Report ?: Sequence 0*(\d+)/);
  return isr ? `${isr[1]}, no. ${isr[2]}` : title;
}

export const number = (value: number) => value.toLocaleString("en-US");

export const money = (value: number | null) =>
  value === null
    ? "—"
    : value.toLocaleString("en-US", {
        style: "currency",
        currency: "USD",
        notation: value >= 1e6 ? "compact" : "standard",
        maximumFractionDigits: value >= 1e6 ? 1 : 0,
      });

/** Dates arrive as days without a time zone, so they are shown in UTC to avoid slipping a day. */
export const day = (value: string | null) =>
  value
    ? new Date(value).toLocaleDateString("en-GB", {
        day: "numeric",
        month: "short",
        year: "numeric",
        timeZone: "UTC",
      })
    : "—";

/** Some reports arrive as text without page breaks, so their page numbers are unknown. */
export const pageLabel = (page: number | null) => (page ? `page ${page}` : "page unknown");

/** Passages often start with a paragraph number and the marks left by a table. */
export const snippet = (text: string) => text.replace(/^[\d.\s|]+/, "");

/** Much of the source data is typed in capitals. */
export const sentence = (text: string) =>
  text === text.toUpperCase() ? text.charAt(0) + text.slice(1).toLowerCase() : text;
