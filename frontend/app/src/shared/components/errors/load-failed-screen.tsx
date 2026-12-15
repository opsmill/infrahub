import { Button } from "@infrahub/ui";
import type { ReactNode } from "react";

import { Col } from "@/shared/components/container";
import ErrorScreen from "@/shared/components/errors/error-screen";

export interface LoadFailedScreenProps {
  message: ReactNode;
  action: { label: string; onPress: () => void; isPending?: boolean };
}

export function LoadFailedScreen({ message, action }: LoadFailedScreenProps) {
  return (
    <div role="alert">
      <ErrorScreen
        className="flex-none gap-2 p-6 text-sm"
        message={
          <Col className="items-center">
            {message}
            <Button
              variant="outline"
              size="xs"
              isPending={action.isPending}
              onPress={action.onPress}
            >
              {action.label}
            </Button>
          </Col>
        }
      />
    </div>
  );
}
