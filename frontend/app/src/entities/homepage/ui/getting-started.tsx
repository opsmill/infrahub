import { LinkButton, type LinkButtonProps } from "@infrahub/ui";
import { BookOpen, ExternalLink } from "lucide-react";
import type React from "react";
import type { ReactNode } from "react";

import { Separator } from "@/shared/components/aria/separator";
import { Icon } from "@/shared/components/display/icon";

import { HomeCard } from "@/entities/homepage/ui/home-card";
import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";

export const GettingStarted = ({ className }: { className?: string }) => {
  const href = useAppHref();
  return (
    <HomeCard className={className}>
      <HomeCard.Title>
        <span>Getting Started with Infrahub</span>

        <div className="flex items-center gap-3">
          <LinkButton
            variant={"outline"}
            className="flex items-center gap-2"
            href={"https://docs.infrahub.app/"}
            target="_blank"
            rel="noopener noreferrer"
          >
            <BookOpen className="size-4 text-foreground-muted" /> Documentation
            <ExternalLink className="size-4 text-foreground-muted" />
          </LinkButton>
        </div>
      </HomeCard.Title>

      <HomeCard.Content>
        <div className="grid grid-cols-1 lg:grid-cols-2">
          <GettingStartedContentItem>
            <GettingStartedContentItem.Title>
              <Icon icon={"mdi:graduation-cap-outline"} className="size-4" />
              Infrahub Labs
              <GettingStartedContentItem.Link
                href={"https://docs.infrahub.app/labs"}
                target="_blank"
                rel="noopener noreferrer"
              >
                Labs
              </GettingStartedContentItem.Link>
            </GettingStartedContentItem.Title>

            <span className="text-foreground-muted">
              Explore our hands-on labs for a deep dive into Infrahub's usage and features.
            </span>
          </GettingStartedContentItem>

          <GettingStartedContentItem>
            <GettingStartedContentItem.Title>
              <Icon icon={"mdi:server"} className="size-4" />
              Nornir
              <GettingStartedContentItem.Link
                href={"https://docs.infrahub.app/nornir/nornir/"}
                target="_blank"
                rel="noopener noreferrer"
              >
                Docs
              </GettingStartedContentItem.Link>
            </GettingStartedContentItem.Title>

            <span className="text-foreground-muted">
              Integrate Infrahub with Nornir for automated network device configuration and
              management.
            </span>
          </GettingStartedContentItem>

          <GettingStartedContentItem>
            <GettingStartedContentItem.Title>
              <Icon icon={"mdi:code-json"} className="size-4" />
              Schema
              <GettingStartedContentItem.Link
                href={"https://docs.infrahub.app/schema/overview"}
                target="_blank"
                rel="noopener noreferrer"
              >
                Docs
              </GettingStartedContentItem.Link>
              <Separator orientation="vertical" className="h-6" />
              <GettingStartedContentItem.Link href={href("/schema")} hideExternal>
                Explore Schema
              </GettingStartedContentItem.Link>
            </GettingStartedContentItem.Title>

            <span className="text-foreground-muted">
              In Infrahub, the schema is at the center of most things.
            </span>
          </GettingStartedContentItem>

          <GettingStartedContentItem>
            <GettingStartedContentItem.Title>
              <Icon icon={"mdi:subscriber-identification-module-outline"} className="size-4" />
              Infrahub Python SDK
              <GettingStartedContentItem.Link
                href={"https://docs.infrahub.app/python-sdk/"}
                target="_blank"
                rel="noopener noreferrer"
              >
                Docs
              </GettingStartedContentItem.Link>
            </GettingStartedContentItem.Title>

            <span className="text-foreground-muted">
              The Infrahub Python SDK greatly simplifies how you can interact with Infrahub
              programmatically.
            </span>
          </GettingStartedContentItem>

          <GettingStartedContentItem>
            <GettingStartedContentItem.Title>
              <Icon icon={"mdi:storefront-outline"} className="size-4" />
              Marketplace
              <GettingStartedContentItem.Link
                href={"https://marketplace.infrahub.app/"}
                target="_blank"
                rel="noopener noreferrer"
              >
                Browse
              </GettingStartedContentItem.Link>
            </GettingStartedContentItem.Title>

            <span className="text-foreground-muted">
              A curated, tested catalog of schemas and collections to jump-start and extend your
              Infrahub instance.
            </span>
          </GettingStartedContentItem>

          <GettingStartedContentItem>
            <GettingStartedContentItem.Title>
              <Icon icon={"mdi:ansible"} className="size-4" />
              Infrahub Ansible Collection
              <GettingStartedContentItem.Link
                href={"https://docs.infrahub.app/ansible/ansible/"}
                target="_blank"
                rel="noopener noreferrer"
              >
                Docs
              </GettingStartedContentItem.Link>
            </GettingStartedContentItem.Title>

            <span className="text-foreground-muted">Infrahub Collection for Ansible Galaxy.</span>
          </GettingStartedContentItem>
        </div>
      </HomeCard.Content>
    </HomeCard>
  );
};

interface GettingStartedContentItemProps {
  children: ReactNode;
}

const GettingStartedContentItemRoot = ({ children }: GettingStartedContentItemProps) => {
  return <div className="p-3">{children}</div>;
};

const GettingStartedContentItemTitle = ({ children }: GettingStartedContentItemProps) => {
  return <div className="flex items-center gap-2 font-semibold">{children}</div>;
};

interface GettingStartedContentItemLinkProps extends LinkButtonProps {
  children?: React.ReactNode;
  hideExternal?: boolean;
}

const GettingStartedContentItemLink = ({
  children,
  hideExternal,
  ...props
}: GettingStartedContentItemLinkProps) => {
  return (
    <LinkButton
      variant={"ghost"}
      className="flex items-center gap-2 px-2 py-1 text-foreground-muted underline"
      {...props}
    >
      {children}
      {!hideExternal && <ExternalLink className="size-4 text-foreground-muted" />}
    </LinkButton>
  );
};

const GettingStartedContentItem = Object.assign(GettingStartedContentItemRoot, {
  Title: GettingStartedContentItemTitle,
  Link: GettingStartedContentItemLink,
});
