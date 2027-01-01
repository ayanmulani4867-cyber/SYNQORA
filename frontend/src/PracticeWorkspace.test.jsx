import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "./context/AuthContext.jsx";
import { ToastProvider } from "./components/UiHelpers.jsx";
import PracticeWorkspace from "./pages/PracticeWorkspace.jsx";

vi.mock("@monaco-editor/react", () => ({
  default: ({ value, onChange }) => (
    <textarea
      aria-label="Mock Monaco editor"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    />
  ),
}));

const SAMPLE_PROBLEM = {
  id: "650000000000000000000001",
  title: "Sum of Two Integers",
  topic: "Basics",
  difficulty: "easy",
  statement: "Read two integers and print their sum.",
  input_format: "Two integers a and b.",
  output_format: "Print a + b.",
  constraints: "-1000 <= a, b <= 1000",
  allowed_languages: ["c", "cpp", "java", "python"],
  time_limit_ms: 1000,
  memory_limit_mb: 128,
  checker_mode: "exact",
  sample_cases: [{ input: "10 20\n", output: "30", explanation: "10 + 20 = 30" }],
};

function jsonResp(data, ok = true, status = 200) {
  return Promise.resolve({
    ok,
    status,
    headers: { get: () => "application/json" },
    json: async () => data,
  });
}

function renderWorkspace() {
  return render(
    <ToastProvider>
      <AuthProvider>
        <MemoryRouter initialEntries={[`/practice/${SAMPLE_PROBLEM.id}`]}>
          <Routes>
            <Route path="/practice/:id" element={<PracticeWorkspace />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </ToastProvider>
  );
}

describe("PracticeWorkspace Run Code & Submit Solution", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  it("runs custom input, updates input, submits Accepted/WA/CE, and prevents duplicate submits", async () => {
    let runCounter = 0;
    let submitPostCount = 0;
    const runStore = {};
    const subStore = {};

    vi.stubGlobal(
      "fetch",
      vi.fn((url, init = {}) => {
        const u = String(url);
        const method = (init.method || "GET").toUpperCase();
        if (u.includes("/api/auth/me")) {
          return jsonResp({
            authenticated: true,
            csrf_token: "csrf-1",
            user: { id: "u1", username: "student1", role: "student", display_name: "Student 1" },
          });
        }
        if (u.includes("/api/ready")) {
          return jsonResp({ status: "ready", runner_configured: true, runner_provider: "onlinecompiler", worker_online: true });
        }
        if (u.includes(`/api/problems/${SAMPLE_PROBLEM.id}`)) {
          return jsonResp({ problem: SAMPLE_PROBLEM });
        }
        if (u.includes("/api/drafts") && method === "GET") {
          return jsonResp({ draft: { source: "", revision: 0 } });
        }
        if (u.includes("/api/drafts") && method === "PUT") {
          return jsonResp({ draft: { source: "", revision: 1 } });
        }
        if (u === "/api/runs" && method === "POST") {
          const body = JSON.parse(init.body);
          runCounter += 1;
          const id = `run-${runCounter}`;
          if (body.source.includes("INVALID")) {
            runStore[id] = {
              id,
              status: "completed",
              outcome: "compile_error",
              stdout: "",
              stderr: "",
              compile_output: "SyntaxError: invalid syntax",
              message: "",
              runtime_ms: 15,
              memory_kb: 1024,
            };
          } else {
            const nums = body.stdin.trim().split(/\s+/).map(Number);
            runStore[id] = {
              id,
              status: "completed",
              outcome: "ok",
              stdout: `${nums[0] + nums[1]}\n`,
              stderr: "",
              compile_output: "",
              message: "",
              runtime_ms: 12,
              memory_kb: 9000,
            };
          }
          return jsonResp({ job_id: id, run: { id, status: "queued" } }, true, 202);
        }
        if (u.startsWith("/api/runs/") && method === "GET") {
          const id = u.split("/").pop();
          return jsonResp({ run: runStore[id] });
        }
        if (u === "/api/submissions" && method === "POST") {
          submitPostCount += 1;
          const body = JSON.parse(init.body);
          const id = `sub-${submitPostCount}`;
          if (body.source.includes("WRONG")) {
            subStore[id] = {
              id,
              status: "graded",
              verdict: "wrong_answer",
              passed_count: 0,
              total_count: 3,
              score_percent: 0,
              case_outcomes: [
                { case_index: 0, verdict: "wrong_answer", runtime_ms: 10 },
                { case_index: 1, verdict: "wrong_answer", runtime_ms: 10 },
                { case_index: 2, verdict: "wrong_answer", runtime_ms: 10 },
              ],
              compile_error_summary: "",
              infra_error: false,
            };
          } else {
            subStore[id] = {
              id,
              status: "graded",
              verdict: "accepted",
              passed_count: 3,
              total_count: 3,
              score_percent: 100,
              case_outcomes: [
                { case_index: 0, verdict: "accepted", runtime_ms: 10 },
                { case_index: 1, verdict: "accepted", runtime_ms: 12 },
                { case_index: 2, verdict: "accepted", runtime_ms: 11 },
              ],
              compile_error_summary: "",
              infra_error: false,
            };
          }
          return jsonResp(
            {
              job_id: id,
              submission: { id, status: "queued", verdict: null, passed_count: 0, total_count: 3, score_percent: 0 },
            },
            true,
            202
          );
        }
        if (u.startsWith("/api/submissions/") && method === "GET") {
          const id = u.split("/").pop();
          return jsonResp({ submission: subStore[id] });
        }
        return jsonResp({});
      })
    );

    renderWorkspace();
    await waitFor(() => expect(screen.getByRole("heading", { name: /Sum of Two Integers/i })).toBeInTheDocument());

    const editor = await screen.findByLabelText(/Mock Monaco editor/i);
    fireEvent.change(editor, { target: { value: "a,b=map(int,input().split())\nprint(a+b)" } });

    // Run with default sample input (10 20)
    fireEvent.click(screen.getByRole("button", { name: /^Run Code$/i }));
    await waitFor(() => expect(screen.getByText(/Matches Sample 1/i)).toBeInTheDocument(), { timeout: 3000 });
    expect(document.querySelector(".cz-console-pre")?.textContent?.trim()).toBe("30");

    // Change to Custom Input tab (kept separate from Sample Input), enter 7 8, and run again
    fireEvent.click(screen.getByRole("tab", { name: /^Custom Input$/i }));
    const stdinBox = screen.getByLabelText(/Custom Input \(STDIN\)/i);
    expect(stdinBox.value).toBe("");
    fireEvent.change(stdinBox, { target: { value: "7 8" } });
    fireEvent.click(screen.getByRole("button", { name: /^Run Code$/i }));
    await waitFor(() => expect(document.querySelector(".cz-console-pre")?.textContent?.trim()).toBe("15"), { timeout: 3000 });

    // Switching back to Sample Input and returning preserves manually entered Custom Input
    fireEvent.click(screen.getByRole("tab", { name: /^Sample Input$/i }));
    fireEvent.click(screen.getByRole("tab", { name: /^Custom Input$/i }));
    expect(screen.getByLabelText(/Custom Input \(STDIN\)/i).value).toBe("7 8");

    // Double-click Submit -> only 1 POST sent, displays Accepted & 100% score
    const submitBtn = screen.getByRole("button", { name: /^Submit Solution$/i });
    fireEvent.click(submitBtn);
    fireEvent.click(submitBtn);
    await waitFor(() => expect(screen.getByText(/Score: 100% \(3 \/ 3 passed\)/i)).toBeInTheDocument(), { timeout: 3000 });
    expect(screen.getAllByText(/Accepted/i).length).toBeGreaterThanOrEqual(1);
    expect(submitPostCount).toBe(1);

    // Wrong Answer displays formatted verdict & 0% score
    fireEvent.change(editor, { target: { value: "# WRONG\nprint(30)" } });
    fireEvent.click(screen.getByRole("button", { name: /^Submit Solution$/i }));
    await waitFor(() => expect(screen.getByText(/Score: 0% \(0 \/ 3 passed\)/i)).toBeInTheDocument(), { timeout: 3000 });
    expect(screen.getAllByText(/Wrong Answer/i).length).toBeGreaterThanOrEqual(1);

    // Invalid code shows Compilation Error and compiler output
    fireEvent.change(editor, { target: { value: "INVALID(" } });
    fireEvent.click(screen.getByRole("button", { name: /^Run Code$/i }));
    await waitFor(() => expect(screen.getByText(/SyntaxError: invalid syntax/i)).toBeInTheDocument(), { timeout: 3000 });
    expect(screen.getByText(/Compilation Error/i)).toBeInTheDocument();
  }, 15000);

  it("recovers from transient /api/ready failure when user clicks Re-check", async () => {
    let readyCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn((url) => {
        const u = String(url);
        if (u.includes("/api/auth/me")) {
          return jsonResp({
            authenticated: true,
            csrf_token: "csrf-1",
            user: { id: "u1", username: "student1", role: "student", display_name: "Student 1" },
          });
        }
        if (u.includes("/api/ready")) {
          readyCalls += 1;
          if (readyCalls <= 2) {
            return Promise.reject(new Error("cold start"));
          }
          return jsonResp({ status: "ready", runner_configured: true, runner_provider: "onlinecompiler" });
        }
        if (u.includes(`/api/problems/${SAMPLE_PROBLEM.id}`)) {
          return jsonResp({ problem: SAMPLE_PROBLEM });
        }
        if (u.includes("/api/drafts")) {
          return jsonResp({ draft: { source: "", revision: 0 } });
        }
        return jsonResp({});
      })
    );

    renderWorkspace();
    const recheckBtn = await screen.findByRole("button", { name: /Re-check/i });
    expect(screen.getByRole("button", { name: /^Run Code$/i })).toBeDisabled();

    fireEvent.click(recheckBtn);
    await waitFor(() => expect(screen.getByRole("button", { name: /^Run Code$/i })).not.toBeDisabled());
    expect(screen.queryByRole("button", { name: /Re-check/i })).not.toBeInTheDocument();
  });

  it("displays instant HTTP 200 sync Run & Submit responses with zero polling requests", async () => {
    let pollCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn((url, init = {}) => {
        const u = String(url);
        const method = (init.method || "GET").toUpperCase();
        if (u.includes("/api/auth/me")) {
          return jsonResp({
            authenticated: true,
            csrf_token: "csrf-1",
            user: { id: "u1", username: "student1", role: "student", display_name: "Student 1" },
          });
        }
        if (u.includes("/api/ready")) {
          return jsonResp({ status: "ready", runner_configured: true, runner_provider: "onlinecompiler", worker_online: true });
        }
        if (u.includes(`/api/problems/${SAMPLE_PROBLEM.id}`)) {
          return jsonResp({ problem: SAMPLE_PROBLEM });
        }
        if (u.includes("/api/drafts")) {
          return jsonResp({ draft: { source: "", revision: 0 } });
        }
        if (u === "/api/runs" && method === "POST") {
          return jsonResp({
            sync: true,
            job_id: "fast-run-1",
            run: {
              id: "fast-run-1",
              status: "completed",
              outcome: "ok",
              stdout: "30\n",
              stderr: "",
              compile_output: "",
              message: "",
              runtime_ms: 9,
              memory_kb: 8000,
            },
          });
        }
        if (u === "/api/submissions" && method === "POST") {
          return jsonResp({
            sync: true,
            job_id: "fast-sub-1",
            submission: {
              id: "fast-sub-1",
              status: "graded",
              verdict: "accepted",
              passed_count: 3,
              total_count: 3,
              score_percent: 100,
              case_outcomes: [
                { case_index: 0, verdict: "accepted", runtime_ms: 8 },
                { case_index: 1, verdict: "accepted", runtime_ms: 9 },
                { case_index: 2, verdict: "accepted", runtime_ms: 9 },
              ],
              compile_error_summary: "",
              infra_error: false,
            },
          });
        }
        if ((u.startsWith("/api/runs/") || u.startsWith("/api/submissions/")) && method === "GET") {
          pollCalls += 1;
        }
        return jsonResp({});
      })
    );

    renderWorkspace();
    const editor = await screen.findByLabelText(/Mock Monaco editor/i);
    fireEvent.change(editor, { target: { value: "a,b=map(int,input().split())\nprint(a+b)" } });

    fireEvent.click(screen.getByRole("button", { name: /^Run Code$/i }));
    await waitFor(() => expect(screen.getByText(/Matches Sample 1/i)).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: /^Submit Solution$/i }));
    await waitFor(() => expect(screen.getByText(/Score: 100% \(3 \/ 3 passed\)/i)).toBeInTheDocument());
    expect(pollCalls).toBe(0);
  });

  it("shows Expected output and extra-text hint when Run output differs from sample", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((url, init = {}) => {
        const u = String(url);
        const method = (init.method || "GET").toUpperCase();
        if (u.includes("/api/auth/me")) {
          return jsonResp({
            authenticated: true,
            csrf_token: "csrf-1",
            user: { id: "u1", username: "student1", role: "student", display_name: "Student 1" },
          });
        }
        if (u.includes("/api/ready")) {
          return jsonResp({ status: "ready", runner_configured: true, runner_provider: "onlinecompiler", worker_online: true });
        }
        if (u.includes(`/api/problems/${SAMPLE_PROBLEM.id}`)) {
          return jsonResp({ problem: SAMPLE_PROBLEM });
        }
        if (u.includes("/api/drafts")) {
          return jsonResp({ draft: { source: "", revision: 0 } });
        }
        if (u === "/api/runs" && method === "POST") {
          return jsonResp({
            sync: true,
            job_id: "diff-run-1",
            run: {
              id: "diff-run-1",
              status: "completed",
              outcome: "ok",
              stdout: "Sum = 30\n",
              stderr: "",
              compile_output: "",
              message: "",
              runtime_ms: 10,
              memory_kb: 8000,
            },
          });
        }
        return jsonResp({});
      })
    );

    renderWorkspace();
    const editor = await screen.findByLabelText(/Mock Monaco editor/i);
    fireEvent.change(editor, { target: { value: 'a,b=map(int,input().split())\nprint("Sum =", a+b)' } });
    fireEvent.click(screen.getByRole("button", { name: /^Run Code$/i }));
    await waitFor(() => expect(screen.getByText(/Differs from Sample 1/i)).toBeInTheDocument());
    expect(screen.getByText(/Expected \(Sample 1\):/i)).toBeInTheDocument();
    expect(screen.getByText(/Extra text printed: output ONLY the answer/i)).toBeInTheDocument();
  });

  it("shows escaped Actual vs Expected on invisible whitespace mismatch (e.g. extra blank line)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((url, init = {}) => {
        const u = String(url);
        const method = (init.method || "GET").toUpperCase();
        if (u.includes("/api/auth/me")) {
          return jsonResp({
            authenticated: true,
            csrf_token: "csrf-1",
            user: { id: "u1", username: "student1", role: "student", display_name: "Student 1" },
          });
        }
        if (u.includes("/api/ready")) {
          return jsonResp({ status: "ready", runner_configured: true, runner_provider: "onlinecompiler", worker_online: true });
        }
        if (u.includes(`/api/problems/${SAMPLE_PROBLEM.id}`)) {
          return jsonResp({ problem: SAMPLE_PROBLEM });
        }
        if (u.includes("/api/drafts")) {
          return jsonResp({ draft: { source: "", revision: 0 } });
        }
        if (u === "/api/runs" && method === "POST") {
          return jsonResp({
            sync: true,
            job_id: "ws-run-1",
            run: {
              id: "ws-run-1",
              status: "completed",
              outcome: "ok",
              stdout: "30\n\n",
              stderr: "",
              compile_output: "",
              message: "",
              runtime_ms: 10,
              memory_kb: 8000,
            },
          });
        }
        return jsonResp({});
      })
    );

    renderWorkspace();
    const editor = await screen.findByLabelText(/Mock Monaco editor/i);
    await waitFor(() => expect(screen.getByRole("button", { name: /^Run Code$/i })).not.toBeDisabled());
    fireEvent.change(editor, { target: { value: "print(30, end='\\n\\n')" } });
    fireEvent.click(screen.getByRole("button", { name: /^Run Code$/i }));
    await waitFor(() => expect(screen.getByText(/Differs from Sample 1/i)).toBeInTheDocument());
    expect(screen.getByText(/Actual: "30\\n" vs Expected: "30"/i)).toBeInTheDocument();
  });

  it("forwards multiline/tab/negative stdin verbatim, handles Clear, and separates stdout/stderr with InputMismatch tip", async () => {
    const sentRequests = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url, init = {}) => {
        const u = String(url);
        const method = (init.method || "GET").toUpperCase();
        if (u.includes("/api/auth/me")) {
          return jsonResp({
            authenticated: true,
            csrf_token: "csrf-1",
            user: { id: "u1", username: "student1", role: "student", display_name: "Student 1" },
          });
        }
        if (u.includes("/api/ready")) {
          return jsonResp({ status: "ready", runner_configured: true, runner_provider: "onlinecompiler", worker_online: true });
        }
        if (u.includes(`/api/problems/${SAMPLE_PROBLEM.id}`)) {
          return jsonResp({ problem: SAMPLE_PROBLEM });
        }
        if (u.includes("/api/drafts")) {
          return jsonResp({ draft: { source: "", revision: 0 } });
        }
        if (u === "/api/runs" && method === "POST") {
          const body = JSON.parse(init.body);
          sentRequests.push({ input_source: body.input_source, stdin: body.stdin });
          if (body.stdin === "bad\n20") {
            return jsonResp({
              sync: true,
              job_id: "ime-1",
              run: {
                id: "ime-1",
                status: "completed",
                outcome: "runtime_error",
                input_source: body.input_source,
                sample_index: body.sample_index ?? null,
                stdin: body.stdin,
                stdin_bytes: body.stdin.length,
                stdout: "started\n",
                stderr: "Exception in thread \"main\" java.util.InputMismatchException\n\tat Main.main(Main.java:6)\n",
                compile_output: "",
                message: "",
                runtime_ms: 210,
                memory_kb: 200000,
              },
            });
          }
          if (body.stdin === "") {
            return jsonResp({
              sync: true,
              job_id: "empty-1",
              run: {
                id: "empty-1",
                status: "completed",
                outcome: "runtime_error",
                input_source: body.input_source,
                sample_index: body.sample_index ?? null,
                stdin: "",
                stdin_bytes: 0,
                stdout: "",
                stderr: "java.util.NoSuchElementException\n",
                compile_output: "",
                message: "",
                runtime_ms: 190,
                memory_kb: 200000,
              },
            });
          }
          const nums = body.stdin.trim().split(/\s+/).map(Number);
          return jsonResp({
            sync: true,
            job_id: "ok-stdin",
            run: {
              id: "ok-stdin",
              status: "completed",
              outcome: "ok",
              input_source: body.input_source,
              sample_index: body.sample_index ?? null,
              stdin: body.stdin,
              stdin_bytes: body.stdin.length,
              stdout: `${nums[0] + nums[1]}\n`,
              stderr: "",
              compile_output: "",
              message: "",
              runtime_ms: 120,
              memory_kb: 200000,
            },
          });
        }
        return jsonResp({});
      })
    );

    renderWorkspace();
    const editor = await screen.findByLabelText(/Mock Monaco editor/i);
    await waitFor(() => expect(screen.getByRole("button", { name: /^Run Code$/i })).not.toBeDisabled());

    // Load Sample 1 into Custom Input explicitly via button
    fireEvent.click(screen.getAllByRole("button", { name: /Load into Custom Input/i })[0]);
    const stdinBox = screen.getByLabelText(/Custom Input \(STDIN\)/i);
    expect(stdinBox.value).toBe("10 20\n");

    fireEvent.change(editor, { target: { value: "import java.util.*; public class Main{}" } });
    fireEvent.change(stdinBox, { target: { value: "10\n20" } });
    fireEvent.click(screen.getByRole("button", { name: /^Run Code$/i }));
    await waitFor(() => expect(screen.getByText(/Custom: 5 B/i)).toBeInTheDocument());
    expect(document.querySelector(".cz-console-pre")?.textContent?.trim()).toBe("30");

    // Multiline negative + tab preserved verbatim
    fireEvent.change(stdinBox, { target: { value: "-5\t10" } });
    fireEvent.click(screen.getByRole("button", { name: /^Run Code$/i }));
    await waitFor(() => expect(document.querySelector(".cz-console-pre")?.textContent?.trim()).toBe("5"));

    // Separate stdout + stderr + InputMismatchException tip showing exact stdin sent
    fireEvent.change(stdinBox, { target: { value: "bad\n20" } });
    fireEvent.click(screen.getByRole("button", { name: /^Run Code$/i }));
    await waitFor(() => expect(screen.getByText(/Errors \(stderr\):/i)).toBeInTheDocument());
    expect(screen.getByText(/Output \(stdout\):/i)).toBeInTheDocument();
    expect(screen.getByText(/Scanner\.nextInt\(\)/i)).toBeInTheDocument();

    // Clear button empties stdin: blocks Java Scanner program with a clear validation message
    fireEvent.click(screen.getByRole("button", { name: /^Clear$/i }));
    fireEvent.change(screen.getByLabelText(/^Language$/i), { target: { value: "java" } });
    fireEvent.change(editor, { target: { value: "import java.util.Scanner; public class Main { Scanner sc = new Scanner(System.in); }" } });
    fireEvent.click(screen.getByRole("button", { name: /^Run Code$/i }));
    await waitFor(() => expect(screen.getByText(/Input required:/i)).toBeInTheDocument());
    expect(sentRequests).toHaveLength(3);

    // Non-stdin program still runs cleanly with empty stdin (0 B) and server-side NoSuchElementException tip remains intact
    fireEvent.change(editor, { target: { value: "public class Main { public static void main(String[] a){} }" } });
    fireEvent.click(screen.getByRole("button", { name: /^Run Code$/i }));
    await waitFor(() => expect(screen.getByText(/Custom: 0 B/i)).toBeInTheDocument());
    expect(screen.getByText(/tried to read more input than provided/i)).toBeInTheDocument();

    expect(sentRequests).toEqual([
      { input_source: "custom", stdin: "10\n20" },
      { input_source: "custom", stdin: "-5\t10" },
      { input_source: "custom", stdin: "bad\n20" },
      { input_source: "custom", stdin: "" },
    ]);
  });

  it("warns on malformed MongoDB sample input without silently modifying it", async () => {
    const malformedProblem = {
      ...SAMPLE_PROBLEM,
      id: "650000000000000000000002",
      sample_cases: [{ input: "Input: 10, 20\\n\u00a0", output: "30", explanation: "" }],
    };
    const sent = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url, init = {}) => {
        const u = String(url);
        const method = (init.method || "GET").toUpperCase();
        if (u.includes("/api/auth/me")) {
          return jsonResp({
            authenticated: true,
            csrf_token: "csrf-1",
            user: { id: "u1", username: "student1", role: "student", display_name: "Student 1" },
          });
        }
        if (u.includes("/api/ready")) {
          return jsonResp({ status: "ready", runner_configured: true, runner_provider: "onlinecompiler", worker_online: true });
        }
        if (u.includes("/api/problems/")) {
          return jsonResp({ problem: malformedProblem });
        }
        if (u.includes("/api/drafts")) {
          return jsonResp({ draft: { source: "", revision: 0 } });
        }
        if (u === "/api/runs" && method === "POST") {
          const body = JSON.parse(init.body);
          sent.push(body);
          return jsonResp({
            sync: true,
            job_id: "sample-bad",
            run: {
              id: "sample-bad",
              status: "completed",
              outcome: "runtime_error",
              input_source: "sample",
              sample_index: 0,
              stdin: body.stdin,
              stdin_bytes: body.stdin.length,
              stdout: "",
              stderr: "Exception in thread \"main\" java.util.InputMismatchException\n\tat Main.main(Main.java:6)\n",
              compile_output: "",
              message: "",
              runtime_ms: 150,
              memory_kb: 200000,
            },
          });
        }
        return jsonResp({});
      })
    );

    renderWorkspace();
    const editor = await screen.findByLabelText(/Mock Monaco editor/i);
    await waitFor(() => expect(screen.getByRole("button", { name: /^Run Code$/i })).not.toBeDisabled());
    expect(screen.getByText(/Sample 1 input format warning:/i)).toBeInTheDocument();
    expect(screen.getByText(/Contains invisible Unicode/i)).toBeInTheDocument();

    fireEvent.change(editor, { target: { value: "public class Main{}" } });
    fireEvent.click(screen.getByRole("button", { name: /^Run Code$/i }));
    await waitFor(() => expect(screen.getByText(/Sample 1:\s*\d+\s*B/i)).toBeInTheDocument());
    expect(screen.getByText(/Fix this sample input in Question Bank/i)).toBeInTheDocument();
    expect(sent[0].input_source).toBe("sample");
    expect(sent[0].sample_index).toBe(0);
    // Raw malformed input was NOT silently altered
    expect(sent[0].stdin).toBe("Input: 10, 20\\n\u00a0");
  });
});
