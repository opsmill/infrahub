export const objectDecisionOptions = [
  {
    value: 1,
    label: "Deny everywhere",
    description: "Unless a narrower permission allows it",
  },
  {
    value: 2,
    label: "Allow on default branch",
    description: "Other branches need another permission",
  },
  {
    value: 4,
    label: "Allow on other branches",
    description: "Every branch except the default branch",
  },
  {
    value: 6,
    label: "Allow in all branches",
    description: "The default branch and every other branch",
  },
];

export const globalDecisionOptions = [
  {
    value: 1,
    label: "Deny",
  },
  {
    value: 6,
    label: "Allow",
  },
];
