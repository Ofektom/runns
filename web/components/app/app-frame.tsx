import type { ReactNode } from "react";

/**
 * The customer app's frame: full height on phones; on screens wider than 480 px the app sits
 * in a 430 px column on #E9E7E0, so it never turns into a website layout. No site header or
 * footer here.
 */
export function AppFrame({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-1 justify-center bg-ground min-[481px]:bg-frame">
      <div
        data-app-frame
        className="relative flex min-h-dvh w-full flex-col bg-ground min-[481px]:max-w-[430px] min-[481px]:shadow-[0_0_40px_rgba(23,32,27,0.12)]"
      >
        {children}
      </div>
    </div>
  );
}
