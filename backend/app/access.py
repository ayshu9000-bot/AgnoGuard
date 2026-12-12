"""Per-product access.

A restricted product is visible to admins and its members only. Products of another
organization are visible to admins only. The rule is enforced on the request's database
session, so a route can't forget it: every ORM query made for a signed-in user leaves out
the products (and everything belonging to them) that the user may not see. Background jobs
use their own sessions and are not filtered.
"""

from sqlalchemy import event, or_, select
from sqlalchemy.orm import Session, with_loader_criteria

from .db import Base

ADMIN_ROLES = ("admin", "platform_admin")
UNFILTERED = {"unfiltered": True}
_PRODUCTS = "hidden_products"
_ASSESSMENTS = "hidden_assessments"


def restrict(db: Session, user) -> None:
    """Remember on this session what `user` may not see."""
    from .models import Assessment, Product, ProductMember

    db.info.pop(_PRODUCTS, None)
    db.info.pop(_ASSESSMENTS, None)
    if user.role in ADMIN_ROLES:
        return
    member_of = select(ProductMember.product_id).where(ProductMember.user_id == user.id)
    hidden = db.scalars(
        select(Product.id).where(
            or_(Product.organization_id != user.organization_id, Product.restricted.is_(True) & Product.id.not_in(member_of))
        ),
        execution_options=UNFILTERED,
    ).all()
    if not hidden:
        return
    assessments = db.scalars(select(Assessment.id).where(Assessment.product_id.in_(hidden)), execution_options=UNFILTERED).all()
    db.info[_PRODUCTS] = list(hidden)
    db.info[_ASSESSMENTS] = list(assessments)


@event.listens_for(Session, "do_orm_execute")
def _leave_out_hidden(state) -> None:
    products = state.session.info.get(_PRODUCTS)
    if not products or not state.is_select or state.is_column_load or state.execution_options.get("unfiltered"):
        return
    assessments = state.session.info.get(_ASSESSMENTS) or []
    options = []
    for mapper in Base.registry.mappers:
        model, columns = mapper.class_, mapper.columns
        if model.__name__ == "Product":
            options.append(with_loader_criteria(model, model.id.not_in(products), include_aliases=True))
            continue
        if model.__name__ == "ProductMember":
            continue
        for name, hidden in (("product_id", products), ("assessment_id", assessments)):
            if name in columns and hidden:
                column = getattr(model, name)
                options.append(with_loader_criteria(model, or_(column.is_(None), column.not_in(hidden)), include_aliases=True))
    state.statement = state.statement.options(*options)
