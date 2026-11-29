import "@testing-library/jest-dom/vitest";

// jsdom has no object URLs; photo previews only need a unique string.
let nextBlob = 0;
URL.createObjectURL = () => `blob:preview-${++nextBlob}`;
URL.revokeObjectURL = () => {};
