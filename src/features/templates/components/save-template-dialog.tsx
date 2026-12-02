import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { z } from "zod";
import { Loader2, Save } from "lucide-react";
import { toast } from "sonner";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input, Textarea } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { queryKeys } from "@/lib/query-keys";
import { templatesApi } from "../api";

export interface SaveTemplateSource {
  type: "project" | "notebook";
  id: string;
  label: string;
}

const saveTemplateSchema = z.object({
  name: z.string().trim().min(3, "Give the template a name of at least 3 characters."),
  description: z
    .string()
    .trim()
    .min(10, "Describe the template in at least 10 characters."),
});

type SaveTemplateValues = z.infer<typeof saveTemplateSchema>;

function defaults(source: SaveTemplateSource | null): SaveTemplateValues {
  return {
    name: source ? `${source.label} template` : "",
    description: source
      ? `Reusable structure derived from ${source.label}.`
      : "",
  };
}

export function SaveTemplateDialog({
  open,
  onOpenChange,
  source,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  source: SaveTemplateSource | null;
}) {
  const queryClient = useQueryClient();
  const form = useForm<SaveTemplateValues>({
    resolver: zodResolver(saveTemplateSchema),
    defaultValues: defaults(source),
  });

  useEffect(() => {
    if (open) form.reset(defaults(source));
  }, [open, source, form]);

  const mutation = useMutation({
    mutationFn: (values: SaveTemplateValues) => {
      if (!source) throw new Error("Nothing to save");
      return source.type === "project"
        ? templatesApi.createFromProject(source.id, values)
        : templatesApi.createFromNotebook(source.id, values);
    },
    onSuccess: (template) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.templates });
      toast.success("Template saved", {
        description: `“${template.name}” is ready on the Templates page.`,
      });
      onOpenChange(false);
    },
    onError: (error: Error) => {
      toast.error("Could not save the template", { description: error.message });
    },
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Save as template</DialogTitle>
          <DialogDescription>
            Reuse this {source?.type === "notebook" ? "notebook structure" : "project structure"}{" "}
            when starting something new. Collaborators and private note bodies are never copied.
          </DialogDescription>
        </DialogHeader>

        <Form {...form}>
          <form
            onSubmit={form.handleSubmit((values) => mutation.mutate(values))}
            className="space-y-4"
          >
            <FormField
              control={form.control}
              name="name"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Template name</FormLabel>
                  <FormControl>
                    <Input placeholder="e.g. Weekly analysis log" {...field} autoFocus />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="description"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Description</FormLabel>
                  <FormControl>
                    <Textarea rows={3} placeholder="What is this template for?" {...field} />
                  </FormControl>
                  <FormDescription>
                    This appears on the template card so the team knows when to use it.
                  </FormDescription>
                  <FormMessage />
                </FormItem>
              )}
            />

            <DialogFooter className="pt-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => onOpenChange(false)}
                disabled={mutation.isPending}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={mutation.isPending || !source}>
                {mutation.isPending ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  <Save className="size-4" />
                )}
                Save template
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
