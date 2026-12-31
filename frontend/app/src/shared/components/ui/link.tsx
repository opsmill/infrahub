import { type Ref, useEffect, useRef } from "react";
import {
  type LinkProps,
  NavLink,
  type NavLinkProps,
  Link as RouterLink,
  useMatch,
  useResolvedPath,
} from "react-router";

import { classNames } from "@/shared/utils/common";

export const Link = (props: LinkProps) => {
  const { children, className, ...propsToPass } = props;

  return (
    <RouterLink
      {...propsToPass}
      className={classNames(
        "cursor-pointer rounded-md underline decoration-dotted hover:decoration-solid",
        className
      )}
    >
      {children}
    </RouterLink>
  );
};

interface LinkTabProps extends Omit<NavLinkProps, "to" | "className"> {
  to: string;
  className?: string;
  scrollIntoViewOnActive?: boolean;
  ref?: Ref<HTMLAnchorElement>;
}

export function LinkTab({
  to,
  className,
  scrollIntoViewOnActive,
  ref: forwardedRef,
  ...props
}: LinkTabProps) {
  const ref = useRef<HTMLAnchorElement>(null);
  const { pathname } = useResolvedPath(to);
  const isActive = !!useMatch({ path: pathname, end: true });

  useEffect(() => {
    if (isActive && scrollIntoViewOnActive) {
      ref.current?.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "nearest" });
    }
  }, [isActive, scrollIntoViewOnActive]);

  return (
    <NavLink
      ref={(node) => {
        ref.current = node;
        if (typeof forwardedRef === "function") return forwardedRef(node);
        if (forwardedRef) forwardedRef.current = node;
      }}
      to={to}
      end
      className={({ isActive }) =>
        classNames(
          "transition-all focus-visible:ring-2 focus-visible:ring-ring-halo focus-visible:outline-hidden",
          "inline-flex h-11 scroll-m-10 items-center gap-2 truncate border-b-2 border-transparent px-3 py-2 text-sm font-medium",
          isActive
            ? "border-custom-blue-600 text-custom-blue-600"
            : "text-foreground-muted hover:border-border-strong hover:text-foreground",
          className
        )
      }
      {...props}
    />
  );
}
