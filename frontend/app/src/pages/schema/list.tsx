import { SchemaSelector } from "@/entities/schema/ui/schema-selector";
import { SchemaViewerStack } from "@/entities/schema/ui/schema-viewer";

function SchemaList() {
  return (
    <div className="flex grow items-stretch">
      <SchemaSelector className="max-w-md shrink-0 grow" />
      {/* biome-ignore lint/nursery/noTailwindArbitraryValue: calc: derived from the viewport minus the header and the license banner, so the value is not a constant */}
      <SchemaViewerStack className="sticky top-2 right-2 m-2 max-h-[calc(100vh-145px-var(--license-banner-height,0px))] min-w-96 max-w-xl grow sm:min-w-130" />
    </div>
  );
}

export function Component() {
  return <SchemaList />;
}
