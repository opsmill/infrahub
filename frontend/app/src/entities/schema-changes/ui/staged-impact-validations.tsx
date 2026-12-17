import type { SchemaChangeImpact } from "@/entities/schema-changes/domain/model/schema-change";
import { getImpactValidationSteps } from "@/entities/schema-changes/domain/rules/staged-schema-change";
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
      <div className="flex flex-col gap-1">
        <h2 id="schema-change-impact-validations-title" className="font-semibold text-base">
          Validations of the impact
        </h2>
        <p className="max-w-prose text-pretty text-foreground-muted text-sm">
          The checks that the impact ran on the data of the branch, with the objects that would fail
          them if the staged schema were applied now.
        </p>
      </div>
      {steps.map((step) => (
        <SchemaChangeValidations
          key={step.id}
          title="Validations"
          validations={step.validations}
          branchName={branchName}
        />
      ))}
    </section>
  );
}
