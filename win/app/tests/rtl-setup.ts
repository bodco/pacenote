// Every test file. Since PB-445 the window mounts only after the shell's sign-in gate answers, one async step after
// render(); on a loaded machine a test then clicked Prepare or Start before the page's first reads had landed, and the
// click was lost. Screen tests whose subject is not the gate start with the gate open (src/signingate.ts, startWith),
// so the window mounts inside render() as before; the gate is still asked and its answer still rules.
// tests/signingate.test.tsx turns this off and starts with no decision, as the app does. Nothing is imported here, so
// every test file's vi.mock of the Tauri API still applies.
(globalThis as { __pnGateStartsOpen?: boolean }).__pnGateStartsOpen = true;
