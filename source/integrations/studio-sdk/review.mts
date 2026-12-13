// Standalone entry point; no @types/node dependency is required.
const implementation: string = './review-cli.mjs';
await import(implementation);
