from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from infrahub_sdk.node import InfrahubNode
from infrahub_sdk.protocols import (
    CoreGeneratorDefinition,
    CoreGeneratorInstance,
    CoreReadOnlyRepository,
    CoreRepository,
)
from infrahub_sdk.schema.repository import InfrahubGeneratorDefinitionConfig
from prefect import State, flow, get_run_logger, task
from prefect.cache_policies import NONE
from prefect.states import Completed, Failed

from infrahub import lock
from infrahub.context import InfrahubContext  # noqa: TC001 needed for prefect flow
from infrahub.core.constants import GeneratorInstanceStatus, InfrahubKind
from infrahub.core.regeneration.definitions import selects_repository
from infrahub.core.regeneration.members import map_subscriber_ids_by_member
from infrahub.events.models import EventContext  # noqa: TC001 needed for prefect flow
from infrahub.generators.constants import GeneratorDefinitionRunSource
from infrahub.generators.models import (
    GeneratorDefinitionModel,
    ProposedChangeGeneratorDefinition,
    RequestGeneratorDefinitionRun,
    RequestGeneratorRun,
)
from infrahub.git.base import extract_repo_file_information
from infrahub.git.repository import get_initialized_repo
from infrahub.git.utils import fetch_proposed_change_generator_definition_targets
from infrahub.workers.dependencies import get_client, get_workflow
from infrahub.workflows.catalogue import REQUEST_GENERATOR_DEFINITION_RUN, REQUEST_GENERATOR_RUN
from infrahub.workflows.utils import add_tags

if TYPE_CHECKING:
    from collections.abc import Coroutine

    from infrahub_sdk.client import InfrahubClient


@flow(
    name="generator-run",
    flow_run_name="Run generator {model.generator_definition.definition_name}",
    persist_result=True,
)
async def run_generator(model: RequestGeneratorRun, context: EventContext) -> None:
    client = get_client()
    client.request_context = context.to_request_context()

    # Each tag update replaces the whole set, so collect the related node ids and send them in one update.
    node_ids = [model.target_id]
    try:
        repository = await get_initialized_repo(
            client=client,
            repository_id=model.repository_id,
            name=model.repository_name,
            repository_kind=model.repository_kind,
            infrahub_branch_name=model.branch_name,
            commit=model.commit,
        )

        generator_definition = InfrahubGeneratorDefinitionConfig(
            name=model.generator_definition.definition_name,
            class_name=model.generator_definition.class_name,
            file_path=model.generator_definition.file_path,
            parameters=model.generator_definition.parameters,
            query=model.generator_definition.query_name,
            targets=model.generator_definition.group_id,
            convert_query_response=model.generator_definition.convert_query_response,
            execute_in_proposed_change=model.generator_definition.execute_in_proposed_change,
            execute_after_merge=model.generator_definition.execute_after_merge,
        )

        commit_worktree = repository.get_commit_worktree(commit=model.commit)

        file_info = extract_repo_file_information(
            full_filename=commit_worktree.directory / generator_definition.file_path,
            repo_directory=repository.directory_root,
            worktree_directory=commit_worktree.directory,
        )
        generator_instance = await _define_instance(model=model, client=client)
        node_ids.append(generator_instance.id)
    finally:
        # Tagging is best-effort observability: it must not fail the run or mask a setup error.
        try:
            await add_tags(branches=[model.branch_name], nodes=node_ids)
        except Exception:  # noqa: BLE001
            get_run_logger().warning(
                f"Failed to tag the run of generator '{model.generator_definition.definition_name}' "
                f"for target '{model.target_name}'",
                exc_info=True,
            )

    try:
        generator_class = generator_definition.load_class(
            import_root=repository.directory_root, relative_path=file_info.relative_repo_path_dir
        )

        generator = generator_class(
            query=generator_definition.query,
            client=client,
            branch=model.branch_name,
            params=model.variables,
            generator_instance=generator_instance.id,
            convert_query_response=generator_definition.convert_query_response,
            execute_in_proposed_change=generator_definition.execute_in_proposed_change,
            execute_after_merge=generator_definition.execute_after_merge,
            infrahub_node=InfrahubNode,
        )
        await generator.run(identifier=generator_definition.name)
        generator_instance.status.value = GeneratorInstanceStatus.READY.value
    except Exception:
        generator_instance.status.value = GeneratorInstanceStatus.ERROR.value
        await generator_instance.update(do_full_update=True)
        raise

    await generator_instance.update(do_full_update=True)


@task(name="generator-define-instance", task_run_name="Define Instance", cache_policy=NONE)
async def _define_instance(model: RequestGeneratorRun, client: InfrahubClient) -> CoreGeneratorInstance:
    if model.generator_instance:
        instance = await client.get(kind=CoreGeneratorInstance, id=model.generator_instance, branch=model.branch_name)
        instance.status.value = GeneratorInstanceStatus.PENDING.value
        await instance.update(do_full_update=True)

    else:
        async with lock.registry.get(
            f"{model.target_id}-{model.generator_definition.definition_id}", namespace="generator"
        ):
            instances = await client.filters(
                kind=CoreGeneratorInstance,
                definition__ids=[model.generator_definition.definition_id],
                object__ids=[model.target_id],
                branch=model.branch_name,
            )
            if instances:
                instance = instances[0]
                instance.status.value = GeneratorInstanceStatus.PENDING.value
                await instance.update(do_full_update=True)
            else:
                instance = await client.create(
                    kind=CoreGeneratorInstance,
                    branch=model.branch_name,
                    data={
                        "name": f"{model.generator_definition.definition_name}: {model.target_name}",
                        "status": GeneratorInstanceStatus.PENDING.value,
                        "object": model.target_id,
                        "definition": model.generator_definition.definition_id,
                    },
                )
                await instance.save()
    return instance


@flow(name="generator-definition-run", flow_run_name="Run all generators")
async def run_generator_definition(
    branch: str,
    context: InfrahubContext,
    source: GeneratorDefinitionRunSource = GeneratorDefinitionRunSource.UNKNOWN,
    exclude_repository_ids: list[str] | None = None,
    include_repository_ids: list[str] | None = None,
) -> None:
    await add_tags(branches=[branch])

    client = get_client()
    client.request_context = context.to_request_context()
    generators = await client.filters(
        kind=CoreGeneratorDefinition, prefetch_relationships=True, populate_store=True, branch=branch
    )

    generator_definitions: list[ProposedChangeGeneratorDefinition] = []

    for generator in generators:
        if (
            (source == GeneratorDefinitionRunSource.PROPOSED_CHANGE and not generator.execute_in_proposed_change.value)
            or (source == GeneratorDefinitionRunSource.MERGE and not generator.execute_after_merge.value)
            or not selects_repository(
                repository_id=generator.repository.peer.id,
                exclude_repository_ids=exclude_repository_ids,
                include_repository_ids=include_repository_ids,
            )
        ):
            continue

        generator_definitions.append(
            ProposedChangeGeneratorDefinition(
                definition_id=generator.id,
                definition_name=generator.name.value,
                class_name=generator.class_name.value,
                file_path=generator.file_path.value,
                query_name=generator.query.peer.name.value,
                query_id=generator.query.peer.id,
                query_payload=generator.query.peer.query.value,
                repository_id=generator.repository.peer.id,
                parameters=generator.parameters.value,
                group_id=generator.targets.peer.id,
                convert_query_response=generator.convert_query_response.value,
                execute_in_proposed_change=generator.execute_in_proposed_change.value,
                execute_after_merge=generator.execute_after_merge.value,
            )
        )

    for generator_definition in generator_definitions:
        model = RequestGeneratorDefinitionRun(branch=branch, generator_definition=generator_definition)
        await get_workflow().submit_workflow(
            workflow=REQUEST_GENERATOR_DEFINITION_RUN, context=context, parameters={"model": model}
        )


@flow(
    name="request-generator-definition-run",
    flow_run_name="Execute generator {model.generator_definition.definition_name}",
    persist_result=True,
)
async def request_generator_definition_run(
    model: RequestGeneratorDefinitionRun, context: InfrahubContext
) -> State[Any]:
    await add_tags(branches=[model.branch], nodes=[model.generator_definition.definition_id])

    client = get_client()
    client.request_context = context.to_request_context()

    # Needs to be fetched before fetching group members otherwise `object` relationship would override
    # existing node in client store without the `name` attribute due to #521
    existing_instances = await client.filters(
        kind=InfrahubKind.GENERATORINSTANCE,
        definition__ids=[model.generator_definition.definition_id],
        include=["object"],
        branch=model.branch,
    )

    group = await fetch_proposed_change_generator_definition_targets(
        client=client, branch=model.branch, definition=model.generator_definition
    )

    instance_by_member = map_subscriber_ids_by_member(
        existing_subscribers=existing_instances,
        definition_name=model.generator_definition.definition_name,
        log=get_run_logger(),
    )

    repository: CoreRepository | CoreReadOnlyRepository | None = await client.get(
        kind=CoreRepository,
        branch=model.branch,
        id=model.generator_definition.repository_id,
        raise_when_missing=False,
    )
    if not repository:
        repository = await client.get(
            kind=CoreReadOnlyRepository,
            branch=model.branch,
            id=model.generator_definition.repository_id,
            raise_when_missing=True,
        )

    tasks: list[Coroutine[Any, Any, Any]] = []
    members: list[tuple[str, str]] = []
    target_members = set(model.target_members)
    for relationship in group.members.peers:
        member = relationship.peer

        if target_members and member.id not in target_members:
            continue

        generator_instance = instance_by_member.get(member.id)
        request_generator_run_model = RequestGeneratorRun(
            generator_definition=GeneratorDefinitionModel.from_pc_generator_definition(model.generator_definition),
            commit=repository.commit.value,
            generator_instance=generator_instance,
            repository_id=repository.id,
            repository_name=repository.name.value,
            repository_kind=repository.typename,
            branch_name=model.branch,
            query=model.generator_definition.query_name,
            variables=await member.extract(params=model.generator_definition.parameters),
            target_id=member.id,
            target_name=member.display_label,
        )
        members.append((request_generator_run_model.target_id, request_generator_run_model.target_name))
        tasks.append(
            get_workflow().execute_workflow(
                workflow=REQUEST_GENERATOR_RUN, context=context, parameters={"model": request_generator_run_model}
            )
        )

    # Let every member run and report each outcome, rather than aborting on the first failure.
    results = await asyncio.gather(*tasks, return_exceptions=True)
    # A cancelled member is a BaseException, not an Exception, so propagate the cancellation
    # instead of letting it slip past the failure filter below and count as a success.
    for result in results:
        if isinstance(result, asyncio.CancelledError):
            raise result
    failures = [
        (target_id, target_name, result)
        for (target_id, target_name), result in zip(members, results, strict=True)
        if isinstance(result, Exception)
    ]
    if not failures:
        return Completed(message=f"Successfully run {len(tasks)} generators")

    succeeded = len(results) - len(failures)
    details = "; ".join(f"{target_name} ({target_id}): {error}" for target_id, target_name, error in failures)
    return Failed(
        message=f"{len(failures)} of {len(results)} generators failed, {succeeded} succeeded: {details}",
        data=ExceptionGroup("generator run failures", [error for *_, error in failures]),
    )
