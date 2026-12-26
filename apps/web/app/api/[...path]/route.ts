import { forward } from "../../../lib/proxy";

export const dynamic = "force-dynamic";

export function GET(request: Request) {
  return forward(request, process.env);
}

export function POST(request: Request) {
  return forward(request, process.env);
}
