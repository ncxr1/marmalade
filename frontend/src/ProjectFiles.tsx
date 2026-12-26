// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useRef, useState } from "react";

import { addFile, listFiles, removeFile } from "./api";
import type { ProjectFile } from "./api";
import { fileSize } from "./format";
import { Icon } from "./icons";
import { IconButton } from "./ui";

/** The files among what is being dropped. A folder can't be read, so it is left out. */
const dropped = (data: DataTransfer) =>
  [...data.items]
    .filter((item) => item.kind === "file" && !item.webkitGetAsEntry()?.isDirectory)
    .flatMap((item) => item.getAsFile() ?? []);

/** The files a project's chats can read. They can be dropped anywhere on its page. */
export function ProjectFiles({ project }: { project: string }) {
  const [files, setFiles] = useState<ProjectFile[]>([]);
  const [reading, setReading] = useState<string[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const [dropping, setDropping] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

  const load = useCallback(
    () =>
      listFiles(project)
        .then(setFiles)
        .catch((error: Error) => setProblems([error.message])),
    [project],
  );
  useEffect(() => void load(), [load]);

  const add = useCallback(
    async (chosen: File[]) => {
      if (!chosen.length) return;
      setProblems([]);
      setReading((now) => [...now, ...chosen.map((file) => file.name)]);
      // One after another, so that many large files aren't all in memory at once.
      for (const file of chosen) {
        try {
          await addFile(project, file);
          await load();
        } catch (error) {
          setProblems((now) => [...now, (error as Error).message]);
        }
        setReading((now) => now.toSpliced(now.indexOf(file.name), 1));
      }
    },
    [project, load],
  );

  useEffect(() => {
    // Anywhere else in the window, a dropped file would open in place of Marmalade.
    const over = (event: DragEvent) => {
      if (!event.dataTransfer?.types.includes("Files")) return;
      event.preventDefault();
      setDropping(true);
    };
    const leave = (event: DragEvent) => {
      if (!event.relatedTarget) setDropping(false);
    };
    const drop = (event: DragEvent) => {
      if (!event.dataTransfer?.types.includes("Files")) return;
      event.preventDefault();
      setDropping(false);
      void add(dropped(event.dataTransfer));
    };
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  }, [add]);

  return (
    <section className={`files ${dropping ? "dropping" : ""}`}>
      <div className="section-head">
        <h2>Files</h2>
        <button type="button" className="button" onClick={() => picker.current?.click()}>
          Add files
        </button>
      </div>
      <input
        ref={picker}
        type="file"
        multiple
        hidden
        aria-label="Add files"
        onChange={({ currentTarget: input }) => {
          void add([...(input.files ?? [])]);
          input.value = ""; // so that the same file can be chosen again
        }}
      />
      {files.length > 0 || reading.length > 0 ? (
        <ul>
          {files.map((file) => (
            <li key={file.id}>
              <Icon name="file" size={16} />
              <span>{file.name}</span>
              <small>{fileSize(file.size)}</small>
              <IconButton
                icon="trash"
                label={`Remove ${file.name}`}
                size={16}
                onClick={() =>
                  void removeFile(project, file.id)
                    .then(load)
                    .catch((error: Error) => setProblems([error.message]))
                }
              />
            </li>
          ))}
          {reading.map((name, index) => (
            <li key={`${name}${index}`}>
              <Icon name="file" size={16} />
              <span className="dim">{name}</span>
              <small>Reading…</small>
            </li>
          ))}
        </ul>
      ) : (
        <p className="dim">
          Drop files here for this project's chats to read. PDF, Word, Excel, PowerPoint, CSV and text files work.
        </p>
      )}
      {problems.map((problem, index) => (
        <p key={index} className="problem">
          {problem}
        </p>
      ))}
    </section>
  );
}
