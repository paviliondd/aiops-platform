import { redirect } from "next/navigation";

/** Decisions are listed under Approvals and conclusions under Incidents, so old links go to the first. */
export default function Page() { redirect("/approvals"); }
