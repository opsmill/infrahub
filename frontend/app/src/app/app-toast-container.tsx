import { useQueryState } from "nuqs";
import { Slide, ToastContainer } from "react-toastify";

import { QSP } from "@/shared/config/qsp";
import { TimeFrameProvider } from "@/shared/routing/time-frame-provider";
import { UrlBranchContext } from "@/shared/routing/use-app-href";

// Notifications outlive the page and its branch provider.
export function AppToastContainer() {
  const [branch] = useQueryState(QSP.BRANCH);
  return (
    <UrlBranchContext value={branch}>
      <TimeFrameProvider>
        <ToastContainer
          hideProgressBar
          transition={Slide}
          autoClose={5000}
          closeOnClick={false}
          newestOnTop
          position="bottom-right"
        />
      </TimeFrameProvider>
    </UrlBranchContext>
  );
}
