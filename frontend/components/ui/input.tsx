import * as React from "react";

import { cn } from "@/lib/utils";

/** shadcn/ui Input. */
function Input({ className, type, ...props }: React.ComponentProps<"input">) {
  return (
    <input
      type={type}
      data-slot="input"
      className={cn(
        "h-9 w-full min-w-0 rounded-md border border-input bg-muted/60 px-3 py-1 text-sm text-foreground",
        "placeholder:text-muted-foreground",
        "focus-visible:border-primary/60 focus-visible:bg-card focus-visible:outline-none",
        "disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}

export { Input };
