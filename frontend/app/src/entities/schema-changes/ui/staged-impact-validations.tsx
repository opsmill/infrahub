import { CountBadge } from "@/shared/components/display/count-badge";

import type { SchemaChangeImpact } from "@/entities/schema-changes/domain/model/schema-change";
import { getImpactValidationSteps } from "@/entities/schema-changes/domain/rules/staged-schema-change";
import { Explanation } from "@/entities/schema-changes/ui/explanation";
import { SchemaChangeValidations } from "@/entities/schema-changes/ui/schema-change-validations";
import { IMPACT_VALIDATIONS_ID } from "@/entities/schema-changes/ui/staged-schema-change-summary";

interface StagedImpactValidationsProps {
  impact: SchemaChangeImpact;
  /** The branch whose data the impact read, which holds the objects that would fail. */
  branchName: string;
}

/** The validations that the impact ran on the data of the branch, with the objects that would fail them. */
export function StagedImpactValidations({ impact, branchName }: StagedImpactValidationsProps) {
  const steps = getImpactValidationSteps(impact);
  if (steps.length === 0) return null;

  return (
    <section
      id={IMPACT_VALIDATIONS_ID}
      tabIndex={-1}
      aria-labelledby="schema-change-impact-validations-title"
      className="flex scroll-mt-4 flex-col gap-4 outline-none"
    >
      <div className="flex items-center gap-2">
        <h2 id="schema-change-impact-validations-title" className="font-semibold text-base">
          Validation results
        </h2>
        <CountBadge
          count={steps.reduce((total, step) => total + step.validations.count, 0)}
          variant="pill"
        />
        <Explanation label="About staged schema validations">
          Each validation checks whether objects on {branchName} meet a constraint in the staged
          schema. For example, if a serial number becomes mandatory, the validation lists devices
          without one. You can apply the schema only after all validations pass.
        </Explanation>
      </div>
      {steps.map((step) => (
        <SchemaChangeValidations
          key={step.id}
          validations={step.validations}
          branchName={branchName}
        />
      ))}
    </section>
  );
}
