import {
  BarChart,
  Bar,
  LineChart,
  Line,
  CartesianGrid,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import type { Data } from "./api";
export default function Chart({ data }: { data: Data }) {
  const { chart, columns, rows } = data;
  const x = columns.indexOf(chart.x!),
    y = columns.indexOf(chart.y!);
  const points = rows.map((row) => ({
    label: String(row[x]),
    value: Number(row[y]),
  }));
  if (chart.kind === "line")
    points.sort((a, b) => a.label.localeCompare(b.label));
  const axes = (
    <>
      <CartesianGrid vertical={false} stroke="#eaeef5" />
      <XAxis
        dataKey="label"
        tickLine={false}
        axisLine={false}
        tickMargin={10}
        minTickGap={14}
      />
      <YAxis
        width={64}
        tickLine={false}
        axisLine={false}
        tickFormatter={(v) =>
          new Intl.NumberFormat("en", { notation: "compact" }).format(v)
        }
      />
      <Tooltip
        cursor={{ fill: "#f3f6fc" }}
        contentStyle={{ borderRadius: 12 }}
      />
    </>
  );
  const props = {
    dataKey: "value",
    name: chart.y!.replaceAll("_", " "),
    isAnimationActive: false,
  };
  return (
    <div className="plot" dir="ltr">
      <ResponsiveContainer width="100%" height={288}>
        {chart.kind === "bar" ? (
          <BarChart data={points}>
            {axes}
            <Bar
              {...props}
              fill="#3559e7"
              radius={[5, 5, 0, 0]}
              maxBarSize={56}
            />
          </BarChart>
        ) : (
          <LineChart data={points}>
            {axes}
            <Line {...props} strokeWidth={3} stroke="#3559e7" />
          </LineChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}
