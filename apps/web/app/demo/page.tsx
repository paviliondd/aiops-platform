import { notFound } from "next/navigation";
import DemoScenario from "./DemoScenario";

export const dynamic = "force-dynamic";

export default function DemoPage() {
  if (process.env.AIOPS_DEMO_MODE !== "true") notFound();
  return <DemoScenario />;
}
